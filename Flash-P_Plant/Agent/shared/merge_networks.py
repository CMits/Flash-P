#!/usr/bin/env python3
"""
Network merge, the pure merge: combine single-trait networks of one species into one baseline
run folder that the existing validators read unchanged.

    python3 Agent/shared/merge_networks.py <MERGED_DIR> <NET> <NET> ...

Reads the source runs (best model of each, via merge_names.load_source) and
``<MERGED_DIR>/data/name_map.json`` (merge_names.py map). Writes ``network/network.json``,
``network/algebraic_equations.json``, ``network/ode_equations.json``,
``data/reconciled_perturbation_dataset.json``, ``data/curated_edges.json``,
``data/evidence.json`` (one record per merged edge, tests re-keyed ``<ABBR>_<id>``), ``data/holdout.json`` and
``data/merge_log.json``. Nothing is written if any check fails (``MergeError``).

The merge is mechanical: union of nodes and edges after renaming, and one rule for an edge
that two networks sign differently (the sign with grounded evidence wins, then the sign with
more distinct DOIs; a tie drops the edge). Judging the result is a later step.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import light_io
from merge_names import (DATABASE, JUDGEMENTS_GROUNDED, STATUS_RANK, SourceError, SourceNet,
                         check_runs, check_species, evidence_status, load_source)
from schemas import NodeType

K_DEFAULT, N_DEFAULT = 1.0, 2
HOLDOUT_FRACTION = 0.2
# Flags that name another test of the same network; they must follow that test's new ID.
TEST_REF_FLAGS = ("twin:", "duplicate_of:")
# Node keys on disk are short; load_source hands them over long.
_NODE_SHORT = {v: k for k, v in light_io._NODE.items()}


class MergeError(ValueError):
    """The networks cannot be merged; nothing has been written."""


# ---------------------------------------------------------------------------
# equation text
# ---------------------------------------------------------------------------

def format_algebraic(node: str, activators: List[str], inhibitors: List[str]) -> str:
    """The builder's algebraic formula (see PIPELINE_REFERENCE.md, Equation formulas)."""
    parts = []
    if activators:
        terms = " * ".join(f"max({a}, 0.01)" for a in activators)
        parts.append(f"({terms})^(1/{len(activators)})")
    if inhibitors:
        parts.append(f"min(1/max({' * '.join(inhibitors)}, 0.1), 10.0)")
    parts.append("gene_modifier")
    return f"{node} = {' * '.join(parts)} + exogenous_supply"


def format_log_linear(node: str, activators: List[str], inhibitors: List[str]) -> str:
    terms = [f"a*ln({a})" for a in activators] + [f"-b*ln({i})" for i in inhibitors]
    return f"ln {node} = " + " + ".join(terms + ["ln(gene_modifier)", "ln(1 + exogenous)"])


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------

def _read_name_map(merged_dir: Path) -> Tuple[Path, dict]:
    path = merged_dir / "data" / "name_map.json"
    if not path.is_file():
        raise MergeError(f"{path} is missing; run merge_names.py map first")
    try:
        name_map = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise MergeError(f"{path} is not valid JSON: {exc}")
    if not isinstance(name_map.get("networks"), dict) or not isinstance(name_map.get("rename"), dict):
        raise MergeError(f"{path} needs 'networks' and 'rename'")
    return path, name_map


def _load_sources(runs: List[Path], name_map: dict) -> List[SourceNet]:
    names = [Path(r).name for r in runs]
    try:
        # the same checks as merge_names.py candidates: the run list may differ between steps
        check_runs(runs)
        by_run = {run: abbr for abbr, run in name_map["networks"].items()}
        if set(by_run) != set(names) or len(by_run) != len(name_map["networks"]):
            raise MergeError(f"name_map.json is for different networks "
                             f"({', '.join(sorted(name_map['networks'].values()))}), "
                             f"not {', '.join(names)}")
        nets = [load_source(Path(r)) for r in runs]
        check_species(nets)
    except SourceError as exc:
        raise MergeError(str(exc)) from exc
    for n in nets:
        n.abbr = by_run[n.run]
    return nets


# ---------------------------------------------------------------------------
# edges
# ---------------------------------------------------------------------------

def _sign(edge: dict) -> int:
    return 1 if int(edge.get("sign", 1)) >= 0 else -1


def _unique(items):
    return list(dict.fromkeys(items))


def _resolve(by_sign: Dict[int, List[dict]]) -> Tuple[Optional[int], str]:
    """Which sign of a disputed edge stands, and by which rule."""
    grounded = {s for s, c in by_sign.items() if any(x["grounded"] for x in c)}
    if len(grounded) == 1:
        return grounded.pop(), "grounded"
    n_dois = {s: len({d for x in c for d in x["dois"]}) for s, c in by_sign.items()}
    if n_dois[1] != n_dois[-1]:
        return max(n_dois, key=n_dois.get), "more_dois"
    return None, "tie_dropped"


def _merge_edges(nets: List[SourceNet], rename: Dict[str, Dict[str, str]]):
    """(merged edges, sign conflicts), edges in order of first appearance."""
    cands: Dict[Tuple[str, str], List[dict]] = {}
    for net in nets:
        ren = rename[net.abbr]
        for e in net.edges:
            s, t = ren.get(e["source"], e["source"]), ren.get(e["target"], e["target"])
            doi = light_io.get_doi(e)
            cands.setdefault((s, t), []).append({
                "net": net.abbr, "eid": e["edge_id"], "x": _sign(e),
                "grounded": e["edge_id"] in net.grounded_eids,
                "dois": [doi] if doi else []})
    edges, conflicts = [], []
    for (s, t), group in cands.items():
        by_sign = {sg: [c for c in group if c["x"] == sg] for sg in (1, -1)}
        kept = 1 if by_sign[1] else -1
        if by_sign[1] and by_sign[-1]:
            kept, rule = _resolve(by_sign)
            conflicts.append({"s": s, "t": t, "kept": kept, "rule": rule, "candidates": group})
            if kept is None:
                continue
        winners = by_sign[kept]
        dois = _unique(d for c in winners for d in c["dois"])
        edges.append({"s": s, "t": t, "x": kept, "d": dois[0] if dois else "", "dois": dois,
                      "from": [{"net": c["net"], "eid": c["eid"]} for c in winners]})
    for i, e in enumerate(edges, 1):
        e["eid"] = f"M{i:03d}"
    return edges, conflicts


# ---------------------------------------------------------------------------
# nodes and equations
# ---------------------------------------------------------------------------

def _short_node(node: dict, new_id: str, nets_in: List[str]) -> dict:
    out = {_NODE_SHORT.get(k, k): v for k, v in node.items()}
    out["id"] = new_id
    out["ty"] = NodeType[node["type"]].value if node.get("type") in NodeType.__members__ \
        else node.get("type")
    out["in"] = nets_in
    return out


def _merge_nodes(nets: List[SourceNet], rename: Dict[str, Dict[str, str]]):
    merged: Dict[str, dict] = {}
    present: Dict[str, List[str]] = defaultdict(list)
    for net in nets:
        for old, node in net.nodes.items():
            new = rename[net.abbr].get(old, old)
            present[new].append(net.abbr)
            if new not in merged:
                merged[new] = _short_node(node, new, present[new])
            elif not merged[new].get("wt") and node.get("wild_type"):
                # the first source left the wild type unlabelled; a later source labels it
                # (merge_names lets only matching or missing labels merge)
                merged[new]["wt"] = node["wild_type"]
    return merged


def _merge_equations(nets, rename, nodes, edges, conflicts) -> List[dict]:
    act: Dict[str, List[str]] = defaultdict(list)
    inh: Dict[str, List[str]] = defaultdict(list)
    for net in nets:
        ren = rename[net.abbr]
        for q in net.equations:
            t = ren.get(q["node"], q["node"])
            act[t] += [ren.get(x, x) for x in q.get("activators", [])]
            inh[t] += [ren.get(x, x) for x in q.get("inhibitors", [])]
    # The equations of the networks disagree exactly where the edges did: drop the losing side.
    for c in conflicts:
        if c["kept"] != 1:
            act[c["t"]] = [x for x in act[c["t"]] if x != c["s"]]
        if c["kept"] != -1:
            inh[c["t"]] = [x for x in inh[c["t"]] if x != c["s"]]
    rows = []
    for nid, node in nodes.items():
        a, i = _unique(act[nid]), _unique(inh[nid])
        # A node another network regulates is no longer a source, whatever its own network said.
        node["src"] = not (a or i)
        rows.append({"n": nid, "ty": node["ty"], "src": node["src"], "a": a, "inh": i,
                     "f": format_algebraic(nid, a, i)})
    return rows


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------

def _rename_flag(flag: str, prefix: str) -> str:
    for p in TEST_REF_FLAGS:
        if flag.startswith(p):
            return f"{p}{prefix}_{flag[len(p):]}"
    return flag


def _rename_test_nodes(row: dict, ren: Dict[str, str], abbr: str) -> None:
    """Rename the node names inside one test record (in place); the merged test file and the
    merged evidence file both use it, so a test names the same nodes in both."""
    if isinstance(row.get("g"), str):
        row["g"] = ren.get(row["g"], row["g"])
    if "ng" in row:
        row["ng"] = [ren.get(g, g) for g in row["ng"]]
    for key in ("m", "exo", "bm", "be"):
        if isinstance(row.get(key), dict):
            row[key] = {ren.get(g, g): v for g, v in row[key].items()}
    if "fl" in row:
        row["fl"] = [_rename_flag(f, abbr) for f in row["fl"]]


def _merge_tests(net: SourceNet, ren: Dict[str, str], trait: str, nodes: Set[str]) -> List[dict]:
    out = []
    for t in net.tests.get("perturbations", []):
        row = dict(t)
        row["id"] = f"{net.abbr}_{t['id']}"
        row["phenotype_node"] = trait
        row["source_run"] = net.run
        # ng may name genes that are not nodes of the source network (a composite member,
        # rt cm: ng GAI, m DELLA; family members, rt fm). The validators give every ng name a
        # modifier, which a single network ignores for a non-node; in the merge such a name
        # could be another network's node and be perturbed too, so it is left out of ng.
        if "ng" in row:
            row["ng"] = [g for g in row["ng"] if g in net.nodes]
        _rename_test_nodes(row, ren, net.abbr)
        used = set(row.get("ng", [])) | {g for k in ("m", "exo", "bm", "be")
                                         for g in row.get(k, {})}
        missing = sorted(used - nodes)
        if missing:
            raise MergeError(f"{row['id']}: node(s) {', '.join(missing)} are not in the merged "
                             f"network (check the name map)")
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# evidence
# ---------------------------------------------------------------------------

def _by_eid(records: List[dict]) -> Dict[str, dict]:
    return {r["eid"]: r for r in records if isinstance(r, dict) and "eid" in r}


def _merged_judgement(judgements: List[Optional[str]]) -> str:
    """supported if any source says so, else partial, else the first source's judgement."""
    for level in JUDGEMENTS_GROUNDED:
        if level in judgements:
            return level
    # No source read this edge: leave the judgement empty. evidence_prepare/compare treat a row
    # without a judgement as not yet read (reader_rows), and "unread" is not in the schema.
    return next((j for j in judgements if j), "")


def _merged_status(rows: List[dict]) -> dict:
    """The best verification status among the sources' rows (STATUS_RANK; the first source on
    a tie), with that row's verification_reason and, for ``database``, its ``kegg`` record, so
    a KEGG-grounded edge stays grounded in the merged network. No source row with a status:
    {} (the merged row then has none, as before)."""
    best = None
    for r in rows:
        st = evidence_status(r)
        if st in STATUS_RANK and (best is None
                                  or STATUS_RANK.index(st) < STATUS_RANK.index(evidence_status(best))):
            best = r
    if best is None:
        return {}
    out = {"verification": evidence_status(best),
           "verification_reason": best.get("verification_reason", "") or ""}
    if out["verification"] == DATABASE and isinstance(best.get("kegg"), dict):
        out["kegg"] = best["kegg"]
    return out


def _merge_curated(nets: List[SourceNet], edges: List[dict], meta: dict) -> dict:
    src = {n.abbr: _by_eid(n.curated.get("edges", [])) for n in nets}
    rows = []
    for e in edges:
        quotes = (src[f["net"]].get(f["eid"], {}).get("qt") for f in e["from"])
        rows.append({**{k: e[k] for k in ("eid", "s", "t", "x", "d", "dois")},
                     "qt": next((q for q in quotes if q), ""), "from": e["from"]})
    return {"metadata": meta, "edges": rows}


def _merge_evidence(nets: List[SourceNet], rename, edges: List[dict], curated: dict,
                    meta: dict) -> dict:
    src = {n.abbr: _by_eid(n.evidence.get("edges", [])) for n in nets}
    cur = {e["eid"]: e["qt"] for e in curated["edges"]}
    rows = []
    for e in edges:
        recs = [(f, src[f["net"]].get(f["eid"], {})) for f in e["from"]]
        quote = next((r["quote"] for _, r in recs if r.get("quote")), cur[e["eid"]])
        # A substituted row has doi = the substitute, previous_doi = the cited paper; analyses
        # read previous_doi-or-doi, so the first source's cited DOI is kept beside the doi.
        prev = next((r["previous_doi"] for _, r in recs if r.get("previous_doi")), "")
        rows.append({"eid": e["eid"], "s": e["s"], "t": e["t"], "x": e["x"], "doi": e["d"],
                     "previous_doi": prev, "quote": quote,
                     "judgement": _merged_judgement([r.get("judgement") for _, r in recs]),
                     **_merged_status([r for _, r in recs]),
                     "from": [{"net": f["net"], "eid": f["eid"],
                               "doi": r.get("doi", ""), "previous_doi": r.get("previous_doi", ""),
                               "judgement": r.get("judgement", ""),
                               "verification": evidence_status(r)}
                              for f, r in recs]})
    perturbations, papers = [], {}
    for n in nets:
        for t in n.evidence.get("perturbations", []):
            row = json.loads(json.dumps(t))
            row["id"] = f"{n.abbr}_{t['id']}"
            row["from"] = {"net": n.abbr, "id": t["id"]}
            _rename_test_nodes(row, rename[n.abbr], n.abbr)
            reader = row.get("reader")
            if isinstance(reader, dict) and isinstance(reader.get("found"), dict):
                reader["found"] = {rename[n.abbr].get(k, k): v for k, v in reader["found"].items()}
            perturbations.append(row)
        for doi, paper in n.evidence.get("papers", {}).items():
            papers.setdefault(doi, paper)
    return {"metadata": meta, "edges": rows, "perturbations": perturbations, "papers": papers}


# ---------------------------------------------------------------------------
# loops
# ---------------------------------------------------------------------------

def _cycles(edges: List[Tuple[str, str]]) -> List[Set[str]]:
    """Strongly connected components of more than one node (iterative Kosaraju)."""
    fwd: Dict[str, List[str]] = defaultdict(list)
    rev: Dict[str, List[str]] = defaultdict(list)
    for s, t in edges:
        fwd[s].append(t)
        rev[t].append(s)
    order, seen = [], set()
    for root in list(fwd) + list(rev):
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(fwd[root]))]
        while stack:
            node, it = stack[-1]
            nxt = next((n for n in it if n not in seen), None)
            if nxt is None:
                order.append(node)
                stack.pop()
            else:
                seen.add(nxt)
                stack.append((nxt, iter(fwd[nxt])))
    comps, done = [], set()
    for root in reversed(order):
        if root in done:
            continue
        comp, todo = set(), [root]
        done.add(root)
        while todo:
            n = todo.pop()
            comp.add(n)
            for m in rev[n]:
                if m not in done:
                    done.add(m)
                    todo.append(m)
        if len(comp) > 1:
            comps.append(comp)
    return comps


def _new_loops(nets, rename, edges) -> List[List[str]]:
    per_net = [c for net in nets for c in _cycles(
        [(rename[net.abbr].get(e["source"], e["source"]),
          rename[net.abbr].get(e["target"], e["target"])) for e in net.edges])]
    merged = _cycles([(e["s"], e["t"]) for e in edges])
    return sorted(sorted(c) for c in merged if not any(c <= p for p in per_net))


# ---------------------------------------------------------------------------
# merge
# ---------------------------------------------------------------------------

def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def merge(merged_dir: Path, runs: List[Path]) -> dict:
    """Write the merged baseline run folder and return the merge log."""
    merged_dir = Path(merged_dir)
    name_path, name_map = _read_name_map(merged_dir)
    nets = _load_sources(list(runs), name_map)
    rename = {n.abbr: name_map["rename"].get(n.abbr, {}) for n in nets}

    nodes = _merge_nodes(nets, rename)
    edges, conflicts = _merge_edges(nets, rename)
    equations = _merge_equations(nets, rename, nodes, edges, conflicts)
    traits = [rename[n.abbr].get(n.phenotype, n.phenotype) for n in nets]
    tests: List[dict] = []
    for net, trait in zip(nets, traits):
        tests += _merge_tests(net, rename[net.abbr], trait, set(nodes))
    held = [f"{n.abbr}_{h}" for n in nets for h in sorted(n.held)]
    species = nets[0].species
    run_names = [n.run for n in nets]

    meta = {"phenotype_node": traits[0], "phenotype_nodes": traits, "species": species,
            "merged_from": run_names}
    curated = _merge_curated(nets, edges, meta)
    evidence = _merge_evidence(nets, rename, edges, curated, meta)
    ode_rows = [{"node": q["n"], "activators": q["a"], "inhibitors": q["inh"],
                 "formula": format_log_linear(q["n"], q["a"], q["inh"])} for q in equations]
    log = {
        "source_networks": [
            {"run": n.run, "dir": str(Path(n.dir).resolve()), "abbr": n.abbr, "phenotype": t, "nodes": len(n.nodes),
             "edges": len(n.edges),
             # 0 when the run has no evidence.json: then only DOI counts settle its sign conflicts
             "grounded_edges": sum(e["edge_id"] in n.grounded_eids for e in n.edges),
             "tests": len(n.tests.get("perturbations", [])),
             "held": len(n.held)} for n, t in zip(nets, traits)],
        "merged": {"nodes": len(nodes), "edges": len(edges), "tests": len(tests)},
        # a run may lack these files (merge proceeds); the merged records for it are then thin
        "sources_without_evidence": [n.abbr for n in nets if not n.evidence],
        "sources_without_curated_edges": [n.abbr for n in nets if not n.curated],
        "shared_nodes": {i: n["in"] for i, n in nodes.items() if len(n["in"]) > 1},
        "sign_conflicts": conflicts,
        "new_loops": _new_loops(nets, rename, edges),
        "name_map": str(name_path),
    }

    _write(merged_dir / "network" / "network.json",
           {"metadata": meta, "nodes": list(nodes.values()),
            "edges": [{k: e[k] for k in ("eid", "s", "t", "x", "d", "dois", "from")}
                      for e in edges]})
    _write(merged_dir / "network" / "algebraic_equations.json",
           {"metadata": {**meta, "total_equations": len(equations)}, "equations": equations})
    _write(merged_dir / "network" / "ode_equations.json",
           {"metadata": {"method": "ODE (log-linear response)", "K": K_DEFAULT, "n": N_DEFAULT},
            "equations": ode_rows})
    _write(merged_dir / "data" / "reconciled_perturbation_dataset.json",
           {"metadata": {**meta, "total_tested": len(tests)}, "perturbations": tests})
    _write(merged_dir / "data" / "curated_edges.json", curated)
    _write(merged_dir / "data" / "evidence.json", evidence)
    _write(merged_dir / "data" / "holdout.json",
           {"fraction": HOLDOUT_FRACTION,
            "method": "union of the source networks' held-back fifths", "held_out": held})
    _write(merged_dir / "data" / "merge_log.json", log)
    return log


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 3:
        print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 2
    try:
        log = merge(Path(args[0]), [Path(a) for a in args[1:]])
    except MergeError as exc:
        print(f"merge refused: {exc}", file=sys.stderr)
        return 1
    m = log["merged"]
    print(f"merged {len(args) - 1} networks: {m['nodes']} nodes, {m['edges']} edges, "
          f"{m['tests']} tests; {len(log['sign_conflicts'])} sign conflicts, "
          f"{len(log['new_loops'])} new loops")
    return 0


if __name__ == "__main__":
    sys.exit(main())
