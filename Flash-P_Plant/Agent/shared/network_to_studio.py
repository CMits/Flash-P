#!/usr/bin/env python3
"""
Build the **FLASH-P Studio** — a single self-contained HTML app embedding ALL of
your built networks, with three views:

  - Browse   : pick a network
  - View     : interactive Cytoscape graph (click a node -> function + edge DOIs)
  - Simulate : perturbate the network (KO/KD/OE + treatments), three solvers
               (Algebraic / RWR / ODE), live convergence chart + node table.

It is a faithful local port of the website's simulate page
(FLASHP_WEBSITE/Flash-P-AI). Like network.html the data, style and JS are embedded,
so the file works by double-click — no server, no install, no upload. Re-run this
to refresh after building new networks (the Export step does this automatically).

Usage:
    python Agent/shared/network_to_studio.py <networks_dir> [--no-open] [--also DIR ...]

  <networks_dir> is the folder that CONTAINS your trait networks (e.g. `networks`
  or `Networks_Flash-P`). Each run folder (one with `network/network.json`) is embedded
  ONCE, from its best model (`best_model.best_model`): the best refinement iteration if
  refinement ran, else `network/`. The entry's "model" says which. Several runs of one trait
  (run folders `<Trait>_<Sp>__<run id>`, `Agent/shared/run_folder.py`) are each embedded and
  labelled by their run id. `--also` adds run folders kept elsewhere (e.g. networks_archive/).
  By default the finished Studio auto-opens in your default browser; pass
  --no-open to just write the file (e.g. for headless / scripted runs).

Output: <networks_dir>/Flash-P_Studio.html
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
import webbrowser
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
import evidence_join
import light_io
from flashp_version import get_version, get_version_info
from provenance.resolve import (CO_MENTIONED, DATABASE, LEGACY_STATUS, SUBSTITUTED, UNGROUNDED,
                                normalise_status)

# The Studio template keys its badges, filters and CSS classes on the legacy status
# names (verified / repaired / quarantine) and shows the new ones as labels. Translate
# on embed, so evidence.json files of either vintage render the same. ``database`` (a
# KEGG reaction grounds the edge) has no legacy name and keeps its own key and badge.
_STUDIO_KEY = {**{new: old for old, new in LEGACY_STATUS.items()}, DATABASE: DATABASE}


def _studio_status(status: str) -> str:
    return _STUDIO_KEY.get(normalise_status(status), "quarantine")

# Reuse the visualiser's plumbing (payload build, library inlining, style load).
import network_to_visual as viz

VISUAL_DIR = viz.VISUAL_DIR
TEMPLATE_FILE = VISUAL_DIR / "studio_template.html"
GRAPH_JS_FILE = VISUAL_DIR / "flashp-graph.js"
SIM_JS_FILE = VISUAL_DIR / "flashp-sim.js"
CHART_JS_FILE = VISUAL_DIR / "flashp-chart.js"
PROP_CORE_JS_FILE = VISUAL_DIR / "flashp-prop-core.js"
PROP_VIEW_JS_FILE = VISUAL_DIR / "flashp-prop-view.js"


def _best_method(acc: dict):
    """The headline method: the reported one (``best_model.REPORTED_METHOD``, the ODE) when it
    has a fit, else the highest fit, then MCC, from accuracy_metrics."""
    rep = best_model.REPORTED_METHOD.lower()
    if isinstance(acc.get(rep), dict) and acc[rep].get("accuracy") is not None:
        return rep
    best, best_key = None, None
    for key in ("algebraic", "ode", "rwr"):
        m = acc.get(key)
        if not isinstance(m, dict) or m.get("accuracy") is None:
            continue
        score = (float(m.get("accuracy", 0)), float(m.get("mcc", 0) or 0))
        if best is None or score > best:
            best, best_key = score, key
    return best_key or "algebraic"


def _accuracy_from_results(results: dict) -> dict:
    """accuracy_metrics.json's shape (fit in percent, MCC, best parameters), built from one
    folder's validation results — refinement iterations have no accuracy_metrics.json."""
    acc = {}
    for method, key in (("Algebraic", "algebraic"), ("ODE", "ode"), ("RWR", "rwr")):
        res = results.get(method)
        if not res:
            continue
        m = res.get("metrics") or {}
        params = res.get("parameters") or {}
        # the reported fit: tests whose phenotype changed (best_model.fit_of)
        acc[key] = {"accuracy": best_model.fit_of(res), "unchanged": best_model.unchanged_fit_of(res),
                    "mcc": m.get("mcc"), "kappa": m.get("cohens_kappa")}
        if key == "ode":
            acc[key].update(best_K=params.get("K"), best_n=params.get("n"))
        if key == "rwr":
            acc[key]["best_alpha"] = res.get("best_alpha", params.get("alpha"))
    return acc


# ---------------------------------------------------------------------------
# Environment conditions and gates (spec 2026-11-03-environment-gates-design.md §5, §7)
# ---------------------------------------------------------------------------
MAX_PRESETS = 6


def _pretty(name: str) -> str:
    return str(name).replace("_", " ").strip()


def _is_environment(node: dict) -> bool:
    return str(node.get("ty") or node.get("type") or "").upper() in ("E", "ENVIRONMENT")


def _conditions(network_raw: dict, tests_raw: list) -> dict:
    """Named presets per ENVIRONMENT node for the Studio's Conditions box: the wild-type level
    (1.0, named after the node's ``wt``) and every other level the node takes in the tests, named
    by the most frequent part of the tests' labels at that level that names none of the test's
    perturbed genes (fallback "<node> ×<value>"). At most MAX_PRESETS, the most used, by value."""
    from collections import Counter
    from gates import env_value
    nodes = network_raw.get("nodes") or []
    env = [n for n in nodes if _is_environment(n)]
    env_ids = {n["id"] for n in env}
    out = {}
    for node in env:
        e = node["id"]
        names, uses = {}, Counter()
        for t in tests_raw or []:
            m, exo = t.get("m") or {}, t.get("exo") or {}
            if e not in m and e not in exo:
                continue
            v = round(env_value(e, m, exo), 3)
            if v == 1.0:
                continue
            uses[v] += 1
            genes = [k.lower() for k in m if k not in env_ids]
            parts = [x.strip() for x in re.split(r"\s*\+\s*", str(t.get("g") or "")) if x.strip()]
            for part in parts:
                if not any(g in part.lower() for g in genes):
                    names.setdefault(v, Counter())[part] += 1
        wt = (node.get("wt") or [None])[0]
        presets = [{"name": _pretty(wt) if wt else "Normal", "value": 1.0}]
        taken = {presets[0]["name"].lower()}
        own = {w for w in re.split(r"[^a-z]+", f"{e} {node.get('fn') or ''}".lower()) if len(w) >= 4}
        others = {x.lower() for x in env_ids if x != e}

        def affinity(part):
            # a label part about this node first; one naming another environment node last
            if part.lower() in others:
                return -1
            return 1 if own & {w for w in re.split(r"[^a-z]+", part.lower()) if len(w) >= 4} else 0

        for v, _n in uses.most_common(MAX_PRESETS - 1):
            named = names.get(v)
            best = max(named.items(), key=lambda kv: (affinity(kv[0]), kv[1])) if named else None
            name = _pretty(best[0]) if best else f"{e} ×{v:g}"
            if name.lower() in taken:          # a label shared with wild type or another level: add the level
                name = f"{name} (×{v:g})"
            taken.add(name.lower())
            presets.append({"name": name, "value": v})
        out[e] = {"wt": presets[0]["name"], "presets": sorted(presets, key=lambda x: x["value"])}
    return out


MAX_SCENARIOS = 12


def _scenarios(conditions: dict, tests_raw: list) -> list:
    """Named combinations of conditions for the Studio's "Growing conditions" picker: each distinct
    combination of non-wild-type ENVIRONMENT levels the tests use (levels that are presets only),
    most used first, at most MAX_SCENARIOS: [{name, values: {node: level}, tests}]."""
    from collections import Counter
    from gates import env_value
    env = list(conditions)
    names = {e: {round(p["value"], 3): p["name"] for p in conditions[e]["presets"]} for e in env}
    counts, values = Counter(), {}
    for t in tests_raw or []:
        m, exo = t.get("m") or {}, t.get("exo") or {}
        combo = {}
        for e in env:
            v = round(env_value(e, m, exo), 3)
            if v != 1.0:
                combo[e] = v
        if not combo or any(v not in names[e] for e, v in combo.items()):
            continue
        key = tuple(combo.items())
        counts[key] += 1
        values.setdefault(key, combo)
    return [{"name": " + ".join(names[e][v] for e, v in key), "values": values[key], "tests": n}
            for key, n in counts.most_common(MAX_SCENARIOS)]

def _gates(network_raw: dict, tests_raw: list):
    """Gates written in network.json, in the Studio's form with levels resolved from the tests'
    encoding (gates.resolve_levels): (gates, skipped [{gid, reason}])."""
    from gates import gate_from_record, resolve_levels
    records = network_raw.get("gates") or []
    if not records:
        return [], []
    resolved, skipped = resolve_levels([gate_from_record(r) for r in records], tests_raw or [], network_raw)
    out = []
    for g in resolved:
        target = {"n": g.node} if g.node is not None else {"s": g.source, "t": g.target}
        out.append({"gid": g.gid, **target, "e": g.env, "on": g.on, "open": g.open_value,
                    "closed": g.closed_value, "source": "literature", "papers": 1, "doi": g.doi})
    return out, skipped


def _solver_inputs(paths: best_model.ModelPaths):
    """Compact network + equation + best-param payload the in-browser solvers expect,
    for one model (``best_model`` paths)."""
    network_dir = paths.net_dir
    net = light_io.load(str(paths.network))
    nodes = [{"id": n["id"], "ty": n.get("type") or "GENE", "src": bool(n.get("is_source")),
              **({"wt": list(n["wild_type"])} if n.get("wild_type") else {})}
             for n in net.get("nodes", [])]
    node_ids = {n["id"] for n in net.get("nodes", [])}
    edges = [{"s": e["source"], "t": e["target"], "x": e.get("sign")}
             for e in net.get("edges", [])
             if e["source"] in node_ids and e["target"] in node_ids]

    alg = None
    alg_file = paths.equations
    if alg_file.exists():
        try:
            loaded = light_io.load(str(alg_file))
            # `f` is the published equation string; the Visual Propagation view shows it
            # under each node's arithmetic so the shown sum can be checked against the paper.
            alg = {"equations": [{"n": q.get("node"),
                                  "a": q.get("activators", []) or [],
                                  "inh": q.get("inhibitors", []) or [],
                                  "f": q.get("formula") or q.get("f") or ""}
                                 for q in loaded.get("equations", []) if q.get("node")]}
        except Exception as e:
            print(f"    (equations skipped for {network_dir.name}: {e})")

    acc, best, params = {}, "algebraic", {}
    # The card shows what the result files say (the numbers export and the structure check
    # use); accuracy_metrics.json is a hand-off summary that can go stale, so it is read only
    # when the folder has no result file at all.
    acc_file = paths.results_dir / "accuracy_metrics.json"
    try:
        results = best_model.results_in(paths.results_dir)
        acc = (_accuracy_from_results(results) if results
               else json.loads(acc_file.read_text(encoding="utf-8")) if acc_file.exists()
               else {})
        if acc:
            best = _best_method(acc)
            params = {
                "alpha": (acc.get("rwr") or {}).get("best_alpha"),
                "K": (acc.get("ode") or {}).get("best_K"),
                "n": (acc.get("ode") or {}).get("best_n"),
            }
    except Exception as e:
        print(f"    (accuracy_metrics skipped for {network_dir.name}: {e})")

    out = {"net": {"nodes": nodes, "edges": edges}, "algEq": alg,
           "accuracy": acc, "bestMethod": best, "params": params}
    try:
        net_raw = light_io.read_raw(str(paths.network))
        raw = light_io.read_raw(str(paths.tests)) if paths.tests.exists() else {}
        tests_raw = raw.get("perturbations", []) if isinstance(raw, dict) else (raw or [])
        conditions = _conditions(net_raw, tests_raw)
        gates, skipped = _gates(net_raw, tests_raw)
        for sk in skipped:
            print(f"    (gate {sk['gid']} skipped for {network_dir.name}: {sk['reason']})")
        if conditions:
            out["conditions"] = conditions
            scenarios = _scenarios(conditions, tests_raw)
            if scenarios:
                out["scenarios"] = scenarios
        if gates:
            out["gates"] = gates
    except Exception as e:
        print(f"    (conditions and gates skipped for {network_dir.name}: {e})")
    return out


def _evidence_inputs(network_dir: Path, papers: dict, fulltexts: dict,
                     with_fulltext: bool = True) -> dict:
    """Per-claim provenance from ``data/evidence.json``, for the Studio drawer.

    Papers and full texts are hoisted into shared, DOI-keyed maps rather than copied
    per network: several traits routinely cite the same review, and a 40 kB full text
    embedded four times is 120 kB of pure duplication in a file people open by
    double-click.

    Returns the per-network part only; ``papers`` and ``fulltexts`` are filled in place.
    """
    ev_file = network_dir / "data" / "evidence.json"
    if not ev_file.exists():
        return {}
    try:
        ev = json.loads(ev_file.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"    (evidence skipped for {network_dir.name}: {e})")
        return {}

    for doi, p in (ev.get("papers") or {}).items():
        if doi not in papers:
            papers[doi] = p
        rel = p.get("fulltext_file") or ""
        if with_fulltext and rel and doi not in fulltexts:
            ft_path = network_dir / "data" / rel
            if ft_path.exists():
                fulltexts[doi] = ft_path.read_text(encoding="utf-8", errors="replace")

    # Step 1.6's check of the Step 1 quote against the cited paper (information only).
    QUOTE_KEYS = ("quote", "quote_check", "quote_locator", "quote_direction_ok", "quote_note")

    # Only the fields the drawer renders — `tried` trails and reasons stay in the JSON
    # on disk, where someone auditing a verdict can read them at full length.
    def slim(rows, keys):
        out = []
        for r in rows:
            d = {k: r.get(k) for k in keys if r.get(k) not in (None, "")}
            d["verification"] = _studio_status(r.get("verification", ""))
            out.append(d)
        return out

    summary = dict(ev.get("summary") or {})
    for kind in ("edges", "perturbations"):
        counts: dict = {}
        for status, n in (summary.get(kind) or {}).items():
            key = _studio_status(status)
            counts[key] = counts.get(key, 0) + n
        summary[kind] = counts

    return {
        "summary": summary,
        "edges": slim(ev.get("edges") or [],
                      ("s", "t", "x", "doi", "evidence", "source_locator",
                       "verification", "verification_reason", "confidence", "previous_doi",
                       "species", "species_source") + QUOTE_KEYS),
        "perts": slim(ev.get("perturbations") or [],
                      ("id", "g", "pt", "ed", "sp", "doi", "evidence", "source_locator",
                       "verification", "verification_reason", "confidence", "previous_doi",
                       "species", "species_source", "direction_ok") + QUOTE_KEYS),
    }


def _test_inputs(paths: best_model.ModelPaths) -> dict:
    """Per-test facts for the drawer, from the reported model's reconciled tests: the label
    the test is scored on (``ed``), the original label when refinement changed it
    (``ed0``: structure check 8's definition, ``best_model.relabels_and_removals`` — ed0,
    else the iteration_0 or data/ label), its flags (``fl``) and the inverse-measure mark
    (``inv``). Keyed by test id; directions spelled out (increased / decreased / unchanged)."""
    if not paths.tests.exists():
        return {}
    try:
        tests = light_io.load(str(paths.tests)).get("perturbations", [])
    except Exception as e:
        print(f"    (tests skipped for {paths.net_dir.name}: {e})")
        return {}
    originals = best_model.relabels_and_removals(paths.net_dir, paths).relabels
    out = {}
    for t in tests:
        tid = t.get("test_id")
        if not tid:
            continue
        ed = light_io.normalise_direction(t.get("expected_direction", ""))
        facts = {"ed": ed}
        ed0 = light_io.normalise_direction(originals.get(str(tid), ""))
        if ed0 and ed0 != ed:
            facts["ed0"] = ed0
        fl = t.get("flags") or []
        if fl:
            facts["fl"] = [fl] if isinstance(fl, str) else list(fl)
        if str(t.get("inverse_measure", "")).lower() == "true":
            facts["inv"] = True
        out[tid] = facts
    return out


def network_edge_status_counts(network_dir: Path,
                               paths: best_model.ModelPaths = None) -> dict:
    """Evidence status of each edge IN THE NETWORK (not of every curated claim), for the
    embedded model (``paths``, default ``best_model.best_model(network_dir)``).

    evidence.json's own ``summary`` counts every curated claim, including claims the
    BUILDER left out, so it overstated what the embedded network rests on.
    """
    ev = evidence_join.load_evidence(network_dir)
    if not ev:
        return {}
    by_key = evidence_join.index_edges(ev)
    net = light_io.load(str((paths or best_model.best_model(network_dir)).network))
    # A composite/family node (``mb``) has no evidence of its own — check 6 grounds it
    # through its members — so without ``members`` here a composite edge always counted
    # as "no record" in this console summary even when its members are co-mentioned.
    members = evidence_join.grounding_sets(net.get("nodes", []))
    counts = {CO_MENTIONED: 0, SUBSTITUTED: 0, DATABASE: 0, UNGROUNDED: 0, "no record": 0}
    for e in net.get("edges", []):
        st = evidence_join.status_of(evidence_join.match_edge(e, by_key, members=members)) or "no record"
        counts[st] = counts.get(st, 0) + 1
    return counts


def _built_at(network_dir: Path) -> str:
    """When the run's own network/network.json was last written (local time, to the minute),
    for the Studio's 'Most recent' sort; '' when the run folder has none."""
    nf = network_dir / "network" / "network.json"
    if not nf.exists():
        return ""
    return datetime.datetime.fromtimestamp(nf.stat().st_mtime).strftime("%Y-%m-%dT%H:%M")


def build_network_entry(network_dir: Path, papers: dict, fulltexts: dict,
                        with_fulltext: bool = True,
                        paths: best_model.ModelPaths = None) -> dict:
    """One embedded network: viewer payload (reused) + solver payload + evidence + test
    facts, all from one model (``paths``, default ``best_model.best_model(network_dir)``)."""
    paths = paths or best_model.best_model(network_dir)
    base = viz.build_payload(network_dir, paths)  # {meta, elements, style, annById}
    meta = base["meta"]
    entry = {
        "slug": meta["slug"],
        "model": paths.label,
        "name": meta["phenotype"],
        "species": meta["species"],
        "version": meta["flash_p_version"],
        "nNodes": meta["n_nodes"],
        "nEdges": meta["n_edges"],
        "built": _built_at(network_dir),
        "elements": base["elements"],
        "annById": base["annById"],
    }
    entry.update(_solver_inputs(paths))
    ev = _evidence_inputs(network_dir, papers, fulltexts, with_fulltext)
    if ev:
        entry["ev"] = ev
    entry["tests"] = _test_inputs(paths)
    return entry


def find_networks(root: Path):
    """Every run folder beneath root: a folder with `network/network.json` directly
    beneath it and not inside a `refinement/` folder. (Networks built by the original
    pipeline kept copies at `refinement/iteration_N/network/network.json`; they are drafts
    of the same run, not runs.) Each run is embedded from its best model."""
    runs = []
    for nf in sorted(root.glob("**/network/network.json")):
        run_dir = nf.parent.parent
        if "refinement" not in run_dir.relative_to(root).parts:
            runs.append(run_dir)
    return runs


def collect_runs(root: Path, also=()):
    """The run folders under ``root`` (``find_networks``), then those named in ``also``: each is
    a run folder itself or a folder holding run folders (e.g. ``networks_archive``). Each run once,
    in the order given."""
    runs = find_networks(root) if root.exists() else []
    for extra in also:
        extra = Path(extra)
        found = [extra] if (extra / "network" / "network.json").exists() else find_networks(extra)
        runs += [r for r in found if r not in runs]
    return runs


def _script(path: Path) -> str:
    js = path.read_text(encoding="utf-8", errors="replace").replace("</script", "<\\/script")
    return f"<script>{js}</script>"


def write_studio(networks: list, out_html: Path,
                 papers: dict = None, fulltexts: dict = None) -> bool:
    template = TEMPLATE_FILE.read_text(encoding="utf-8")
    style = json.loads(viz.STYLE_FILE.read_text(encoding="utf-8"))
    vinfo = get_version_info()
    payload = {
        "generated": datetime.date.today().isoformat(),
        "pipeline_version": vinfo["flash_p_version"],
        "pipeline_commit": vinfo.get("git_commit", ""),
        "pipeline_is_release": vinfo.get("is_release", False),
        "style": style,
        "networks": networks,
        # Shared across networks, keyed by DOI — see _evidence_inputs.
        "papers": papers or {},
        "fulltext": fulltexts or {},
    }
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    offline = viz._libs_offline()
    libs_block = offline if offline is not None else viz._libs_cdn()
    title = networks[0]["name"] if len(networks) == 1 else f"{len(networks)} networks"

    html = (
        template
        .replace("<!--FLASHP_LIBS-->", libs_block)
        .replace("<!--FLASHP_GRAPH_JS-->", _script(GRAPH_JS_FILE))
        .replace("<!--FLASHP_SIM_JS-->", _script(SIM_JS_FILE))
        .replace("<!--FLASHP_CHART_JS-->", _script(CHART_JS_FILE))
        .replace("<!--FLASHP_PROP_CORE_JS-->", _script(PROP_CORE_JS_FILE))
        .replace("<!--FLASHP_PROP_VIEW_JS-->", _script(PROP_VIEW_JS_FILE))
        .replace("<!--FLASHP_DATA-->", data_json)
        .replace("<!--FLASHP_TITLE-->", title)
    )
    out_html.write_text(html, encoding="utf-8")
    return offline is not None


def main():
    parser = argparse.ArgumentParser(
        description="Build the FLASH-P Studio (browse + view + simulate) for all networks in a directory.")
    parser.add_argument("networks_dir", help="Directory containing trait networks (e.g. 'networks')")
    parser.add_argument("--no-open", action="store_true",
                        help="Do not auto-open the Studio in a browser after building.")
    parser.add_argument("--lean", action="store_true",
                        help="Embed abstracts but not open-access full texts "
                             "(smaller file; the drawer then shows abstracts only).")
    parser.add_argument("--also", nargs="+", default=[], metavar="DIR",
                        help="Also embed these run folders, or every run folder under these folders "
                             "(e.g. networks_archive/Grain_Size__rice_grain_size_pro_1). "
                             "The Studio is still written to <networks_dir>.")
    args = parser.parse_args()

    root = Path(args.networks_dir)
    if not root.is_absolute():
        root = Path.cwd() / root
    if not root.exists():
        print(f"Error: directory not found: {root}")
        sys.exit(1)

    print(f"\nFlash-P v{get_version()} — Studio builder")
    print(f"Scanning: {root}")

    also = [Path(a) if Path(a).is_absolute() else Path.cwd() / a for a in args.also]
    missing_also = [str(a) for a in also if not a.exists()]
    if missing_also:
        print(f"Error: not found: {', '.join(missing_also)}")
        sys.exit(1)
    dirs = collect_runs(root, also)
    if not dirs:
        print("  No networks found (looked for */network/network.json). Nothing to build.")
        sys.exit(1)

    entries, papers, fulltexts = [], {}, {}
    for d in dirs:
        try:
            entries.append(build_network_entry(d, papers, fulltexts, with_fulltext=not args.lean))
            e = entries[-1]
            note = ""
            ec = network_edge_status_counts(d) if e.get("ev") else {}
            if ec:
                note = (f"  [network edges: {ec.get(CO_MENTIONED, 0)} co-mentioned, "
                        f"{ec.get(SUBSTITUTED, 0)} substituted, {ec.get(DATABASE, 0)} database, "
                        f"{ec.get(UNGROUNDED, 0)} ungrounded, "
                        f"{ec.get('no record', 0)} without an evidence record]")
            print(f"  + {e['slug']}  [{e['model']}]  ({e['nNodes']} nodes, {e['nEdges']} edges){note}")
        except Exception as e:
            print(f"  ! skipped {d.name}: {e}")

    if not entries:
        print("  No networks could be loaded.")
        sys.exit(1)

    missing = [e["name"] for e in entries if not e.get("ev")]
    if missing:
        # Say it plainly rather than shipping a Studio whose Evidence view is silently
        # empty for some networks: the fix is one command.
        print(f"\n  Note: no data/evidence.json for {', '.join(missing)} — the drawer will "
              f"have nothing to show for these.\n"
              f"        Run Step 1.6 on them (Agent/ORCHESTRATOR.md).")

    out_html = root / "Flash-P_Studio.html"
    offline = write_studio(entries, out_html, papers, fulltexts)
    size_mb = out_html.stat().st_size / 1e6
    print(f"\n  Studio saved: {out_html}  ({'offline, self-contained' if offline else 'CDN libraries'}, {size_mb:.1f} MB)")
    print(f"  {len(entries)} network(s) embedded; {len(papers)} paper(s), "
          f"{len(fulltexts)} open-access full text(s).")
    if not args.no_open:
        try:
            webbrowser.open(out_html.resolve().as_uri())
            print("  Opening in your default browser… (re-open any time by double-clicking the file).")
        except Exception as e:
            print(f"  (Could not auto-open — open it yourself by double-click: {out_html})  [{e}]")
    else:
        print("  --no-open set; open it by double-click when you want it — no server needed.")
    print("\nDone!")


if __name__ == "__main__":
    main()
