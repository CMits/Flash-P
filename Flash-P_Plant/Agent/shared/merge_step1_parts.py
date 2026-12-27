"""
Step 1 — merge the workers' part files into the two Step 1 files and the Step 1 report.

    python Agent/shared/merge_step1_parts.py <NET>

The Step 1 workers (discovery, candidates, linking; ``LITERATURE_REVIEW_AGENT.md`` → *Workers*)
run in parallel, so none of them writes ``curated_edges.json`` or ``perturbation_dataset.json``:
each writes one part file, ``<NET>/data/step1_parts/<part>.json``:

    {"part": "discovery_genetic",
     "nodes": {"OsWOX13": "GENE"},
     "fn": {"OsWOX13": "WUSCHEL-RELATED HOMEOBOX 13"},
     "edges": [{"ref": "e1", "s": "OsWOX13", "t": "EHD1", "x": 1, "d": "10.…", "qt": "…"}],
     "tests": [{"ref": "t1", "g": "OsWOX13 oe", "pt": "oe", "ed": "dn", "sp": "Oryza sativa",
                "d": "10.…", "qt": "…"}],
     "discovery_queries": [{"query": "…", "family": "genetic", "tests": ["t1"]}],
     "new_genes": [{"name": "OsWOX13", "tests": ["t1"], "linking_edges": ["e1"]}],
     "linking": [{"name": "OsCOL13", "linking_edges": ["e3"]}],
     "fulltext": {"papers": 39, "candidates": 208, "accepted": ["t2"]}}

Every key but ``part`` is optional. ``ref`` is the part's own name for a new record; a list may
also name a record already in the files by its ID (``T012``, ``E040``).

A worker that saves as it goes writes each batch of new records to the next numbered file,
``<part>.json``, ``<part>.2.json``, ``<part>.3.json`` …, refs running on across them, rather than
rewriting one growing file (each rewrite is model output and stays in its context). The files of
one part are joined in number order (nodes combined, lists appended, ``fulltext`` from the last
file that has it) and merged as that part. The script, one part at a time in name order:
- adds each new node (a node already present keeps its type; a different type is reported),
  and each full name in ``fn`` for a node that has none yet.
  Nodes are added from every part before any edge, so a node one worker declared serves an
  edge another worker wrote;
- gives each new edge and test the next sequential ID, unless it duplicates a record already
  there — the same ``s``, ``t`` and ``x`` for an edge; the same ``g`` (case and spacing aside),
  ``pt``, ``ed``, species and DOI for a test — in which case its ref points to that record;
- adds an edge's end that no part declared as a GENE node when it is a gene a test names, as
  the test writes it, case aside (``TGW6`` for the test ``TGW6 ko``): a linking worker's edge starts at its
  test gene, which has no node until an edge reaches it. Any other end that is not a node leaves
  the edge out (reported);
- appends ``discovery_queries`` (each query's ``tests``: only the tests this part added, as
  ``fulltext.accepted``), merges ``new_genes`` by name, adds a ``linking`` entry's edges
  to the ``new_genes`` entry of that name (a gene that discovery did not bring in has none, and
  its linking edge is recorded only in the edges), and adds ``fulltext`` to
  ``data/step1_report.json``, with refs turned into IDs;
- moves the part to ``data/step1_parts/merged/``.

Then it validates the three files (``validate_schema.py``) and prints one line per part. Exit 1
when a file fails validation or a part cannot be read; 0 otherwise (also with no parts).

    python Agent/shared/merge_step1_parts.py <NET> --check <NET>/data/step1_parts/<part>.json

is a worker's self-check before it finishes: every file of the part loads as JSON, and every
edge's ends are nodes the merge will find (in ``curated_edges.json``, the part's ``nodes`` in any
of its files, or a tested gene).
Lists each edge the merge would leave out; exit 1 when there is one. Changes nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from linking_check import gene_parts                   # noqa: E402
from provenance.litapi import bare_doi                 # noqa: E402

PARTS = "step1_parts"
EDGE_KEYS = ("s", "t", "x", "d", "qt", "gap")
TEST_KEYS = ("g", "pt", "ed", "sp", "d", "qt", "inv")


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _dump(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def part_group(fname: str) -> Tuple[str, int]:
    """(part, number) of a part file: ``linking_1.json`` is 1, ``linking_1.2.json`` is 2."""
    m = re.fullmatch(r"(.+?)(?:\.(\d+))?\.json", fname)
    return (m.group(1), int(m.group(2) or 1)) if m else (fname, 1)


def join_files(bodies: List[dict], names: List[str] | None = None) -> dict:
    """One part from its files, in number order. A ref used twice (a worker that restarted its
    numbering in a later file) would point earlier lists at the wrong record: ValueError."""
    names = names or [f"file {i}" for i in range(1, len(bodies) + 1)]
    seen: Dict[str, str] = {}
    for name, b in zip(names, bodies):
        for rec in list(b.get("edges") or []) + list(b.get("tests") or []):
            ref = rec.get("ref")
            if ref in seen:
                raise ValueError(f"ref {ref} is used in {seen[ref]} and again in {name}; "
                                 f"refs must run on across a part's files")
            if ref:
                seen[ref] = name
    part: dict = {}
    for b in bodies:
        for k, v in b.items():
            if k in ("nodes", "fn"):
                part.setdefault(k, {}).update(v or {})
            elif isinstance(v, list):
                part.setdefault(k, []).extend(v)
            elif k != "fulltext" or v:
                part[k] = v
    return part


def _next_id(records: List[dict], prefix: str, key: str) -> int:
    nums = [int(m.group(1)) for r in records for m in [re.fullmatch(prefix + r"(\d+)", str(r.get(key, "")))] if m]
    return max(nums, default=0) + 1


def _test_key(t: dict) -> Tuple[str, str, str, str, str]:
    return (re.sub(r"\s+", " ", str(t.get("g", ""))).strip().lower(), str(t.get("pt", "")).lower(),
            str(t.get("ed", "")).lower(), re.sub(r"\s+", " ", str(t.get("sp", ""))).strip().lower(), bare_doi(str(t.get("d", ""))).lower())


def tested_genes(tests: List[dict]) -> Dict[str, str]:
    """{lower-case name: name} for each gene a test names, as the test writes it."""
    return {gene.lower(): gene for t in tests for gene, _ in gene_parts(t)}


def missing_ends(part: dict, nodes: Dict[str, str], genes: Dict[str, str]) -> List[str]:
    """The ends of the part's edges that are not nodes, declared nodes or tested genes."""
    known = set(nodes) | set(part.get("nodes") or {})
    return sorted({end for e in part.get("edges") or [] for end in (e.get("s"), e.get("t"))
                   if end not in known and str(end).lower() not in genes})


def merge_part(part: dict, cur: dict, ds: dict, report: dict) -> Dict[str, int]:
    """Merge one part into the loaded files (in place). Returns counts for the summary line."""
    nodes = cur.setdefault("nodes", {})
    edges, tests = cur.setdefault("edges", []), ds.setdefault("perturbations", [])
    counts = {"edges": 0, "edge_dups": 0, "edges_skipped": 0, "tests": 0, "test_dups": 0, "type_clash": 0,
              "genes_added": 0}
    genes = tested_genes(tests + list(part.get("tests") or []))
    for name, ty in (part.get("nodes") or {}).items():
        if name not in nodes:
            nodes[name] = ty
        elif nodes[name] != ty:
            counts["type_clash"] += 1
            print(f"  node {name}: kept type {nodes[name]}, part says {ty}")
    full = cur.setdefault("fn", {})
    for name, fn in (part.get("fn") or {}).items():
        if fn and str(fn).strip() and not full.get(name):
            full[name] = str(fn).strip()
    refs: Dict[str, str] = {}
    added: set = set()                                   # IDs this part created
    by_edge = {(e.get("s"), e.get("t"), int(e.get("x", 0))): e["eid"] for e in edges}
    n = _next_id(edges, "E", "eid")
    for e in part.get("edges") or []:
        key = (e.get("s"), e.get("t"), int(e.get("x", 0)))
        if key in by_edge:
            refs[e.get("ref", "")] = by_edge[key]
            counts["edge_dups"] += 1
            continue
        for end in (e.get("s"), e.get("t")):
            if end not in nodes and str(end).lower() in genes:
                nodes[end] = "G"
                counts["genes_added"] += 1
                print(f"  node {end}: added as a tested gene")
        if e.get("s") not in nodes or e.get("t") not in nodes:
            counts["edges_skipped"] += 1
            print(f"  edge {e.get('s')} -> {e.get('t')}: an end is not a node; left out")
            continue
        eid = f"E{n:03d}"
        n += 1
        edges.append({"eid": eid, **{k: e[k] for k in EDGE_KEYS if k in e and e[k] not in (None, "", False)}})
        by_edge[key] = refs[e.get("ref", "")] = eid
        added.add(eid)
        counts["edges"] += 1
    by_test = {_test_key(t): t["id"] for t in tests}
    n = _next_id(tests, "T", "id")
    for t in part.get("tests") or []:
        key = _test_key(t)
        if key in by_test:
            refs[t.get("ref", "")] = by_test[key]
            counts["test_dups"] += 1
            continue
        tid = f"T{n:03d}"
        n += 1
        tests.append({"id": tid, **{k: t[k] for k in TEST_KEYS if k in t and t[k] not in (None, "", False)}})
        by_test[key] = refs[t.get("ref", "")] = tid
        added.add(tid)
        counts["tests"] += 1

    def ids(items, pattern, new_only=False):
        out = []
        for x in items or []:
            x = refs.get(x, x)
            if re.fullmatch(pattern, str(x)) and x not in out and (x in added or not new_only):
                out.append(x)
        return out

    for q in part.get("discovery_queries") or []:
        report.setdefault("discovery_queries", []).append(
            {"query": q["query"], "family": q["family"], "tests": ids(q.get("tests"), r"T\d{3,}", True)})
    genes = report.setdefault("new_genes", [])
    for g in part.get("new_genes") or []:
        entry = next((x for x in genes if x["name"].lower() == str(g["name"]).lower()), None)
        if entry is None:
            entry = {"name": g["name"], "tests": [], "linking_edges": []}
            genes.append(entry)
        entry["tests"] += [x for x in ids(g.get("tests"), r"T\d{3,}") if x not in entry["tests"]]
        entry["linking_edges"] += [x for x in ids(g.get("linking_edges"), r"E\d{3,}")
                                   if x not in entry["linking_edges"]]
    for g in part.get("linking") or []:
        entry = next((x for x in genes if x["name"].lower() == str(g["name"]).lower()), None)
        if entry is not None:
            entry["linking_edges"] += [x for x in ids(g.get("linking_edges"), r"E\d{3,}")
                                       if x not in entry["linking_edges"]]
    ft = part.get("fulltext")
    if ft:
        rec = report.setdefault("fulltext", {"papers": 0, "candidates": 0, "accepted": []})
        rec["papers"] = max(rec.get("papers", 0), int(ft.get("papers", 0)))
        rec["candidates"] = max(rec.get("candidates", 0), int(ft.get("candidates", 0)))
        rec["accepted"] = rec.get("accepted", []) + [x for x in ids(ft.get("accepted"), r"T\d{3,}", True)
                                                     if x not in rec.get("accepted", [])]
    return counts


def check_candidate_decisions(data: str, part: dict) -> dict:
    """Audit the complete candidate ledger before the native merge."""
    if part.get("edges") or part.get("linking"):
        raise ValueError("candidate assessment cannot add regulatory edges or linking records")
    rows = _load(os.path.join(data, "results_candidates", "_table.json"))
    kept = {r["id"]: r for r in rows if r["status"] == "kept"}
    tests = {r["ref"]: r for r in part.get("tests", [])}
    existing = {r["id"] for r in _load(os.path.join(data, "perturbation_dataset.json"))["perturbations"]}
    seen, accepted = set(), set()
    totals = {"total": len(kept), "reviewed": 0, "accepted": 0, "duplicate": 0, "rejected": 0}
    for decision in part.get("decisions", []):
        cid, outcome = decision.get("id"), decision.get("outcome")
        refs = decision.get("refs", [])
        if cid not in kept or cid in seen or outcome not in ("accepted", "duplicate", "rejected") or not str(decision.get("reason", "")).strip():
            raise ValueError(f"invalid or repeated candidate decision: {cid}")
        if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
            raise ValueError(f"{cid}: invalid refs")
        if outcome == "accepted":
            if not refs or any(ref not in tests or ref in accepted for ref in refs):
                raise ValueError(f"{cid}: accepted refs must name new, unique tests")
            for ref in refs:
                test = tests[ref]
                if test.get("qt") != kept[cid]["qt"] or bare_doi(test.get("d", "")).lower() != bare_doi(kept[cid]["doi"]).lower():
                    raise ValueError(f"{cid}: accepted test changed the source or quotation")
            accepted.update(refs)
        elif outcome == "duplicate":
            if not refs or any(ref not in existing and ref not in tests for ref in refs):
                raise ValueError(f"{cid}: duplicate must reference a known test")
        elif refs:
            raise ValueError(f"{cid}: rejected candidate must have empty refs")
        seen.add(cid)
        totals[outcome] += 1
    if seen != set(kept):
        raise ValueError(f"missing decisions: {', '.join(sorted(set(kept) - seen))}")
    ft = part.get("fulltext", {})
    if accepted != set(tests) or accepted != set(ft.get("accepted", [])) or ft.get("candidates") != len(kept):
        raise ValueError("accepted refs, tests and fulltext totals disagree")
    totals["reviewed"] = len(seen)
    return {**totals, "decisions": part.get("decisions", [])}


def check(data: str, path: str) -> int:
    folder, base = os.path.dirname(path) or ".", part_group(os.path.basename(path))[0]
    siblings = sorted((part_group(f)[1], f) for f in os.listdir(folder)
                      if f.endswith(".json") and part_group(f)[0] == base)
    try:
        part = (join_files([_load(os.path.join(folder, f)) for _, f in siblings], [f for _, f in siblings])
                if siblings else join_files([_load(path)], [os.path.basename(path)]))
    except (OSError, ValueError) as exc:
        print(f"{path}: cannot be read ({exc})")
        return 1
    if base == "candidates" and ("decisions" in part or os.path.isfile(os.path.join(data, "results_candidates", "_table.json"))):
        try:
            check_candidate_decisions(data, part)
        except (OSError, ValueError, KeyError) as exc:
            print(f"candidate decision check failed: {exc}")
            return 1
    cur = _load(os.path.join(data, "curated_edges.json"))
    tests = _load(os.path.join(data, "perturbation_dataset.json")).get("perturbations", [])
    missing = missing_ends(part, cur.get("nodes") or {}, tested_genes(tests + list(part.get("tests") or [])))
    for e in part.get("edges") or []:
        bad = [end for end in (e.get("s"), e.get("t")) if end in missing]
        if bad:
            print(f"edge {e.get('ref')} {e.get('s')} -> {e.get('t')}: {', '.join(bad)} is not a node; "
                  f"declare it in \"nodes\" with its type, or use the node's name as curated_edges.json spells it")
    print(f"{base}: {len(siblings)} file(s), {len(part.get('edges') or [])} edges, {len(part.get('tests') or [])} tests; "
          + ("ok" if not missing else f"{len(missing)} undeclared node(s)"))
    return 1 if missing else 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    ap.add_argument("--check", metavar="PART", help="check one part file before it is merged")
    args = ap.parse_args(argv)
    data = os.path.join(args.net, "data")
    if args.check:
        return check(data, args.check)
    parts_dir = os.path.join(data, PARTS)
    files = sorted(f for f in os.listdir(parts_dir) if f.endswith(".json")) if os.path.isdir(parts_dir) else []
    if not files:
        print("no part files to merge")
        return 0
    cur_p, ds_p = os.path.join(data, "curated_edges.json"), os.path.join(data, "perturbation_dataset.json")
    rep_p = os.path.join(data, "step1_report.json")
    cur, ds = _load(cur_p), _load(ds_p)
    report = _load(rep_p) if os.path.isfile(rep_p) else {
        "metadata": {k: v for k, v in (ds.get("metadata") or {}).items()
                     if k in ("flash_p_version", "build_variant", "phenotype", "species", "created")},
        "draft": {"edges": len(cur.get("edges", [])), "tests": len(ds.get("perturbations", []))}}
    status = 0
    done = os.path.join(parts_dir, "merged")
    os.makedirs(done, exist_ok=True)
    groups: Dict[str, List[Tuple[int, str]]] = {}
    for f in files:
        name, num = part_group(f)
        groups.setdefault(name, []).append((num, f))
    parts, part_files = {}, {}
    for name in sorted(groups):
        fs = [f for _, f in sorted(groups[name])]
        try:
            parts[name] = join_files([_load(os.path.join(parts_dir, f)) for f in fs], fs)
            part_files[name] = fs
        except (OSError, ValueError) as exc:
            print(f"{name}: cannot be read ({exc}); left in place")
            status = 1
    if "candidates" in parts and ("decisions" in parts["candidates"] or os.path.isfile(os.path.join(data, "results_candidates", "_table.json"))):
        try:
            assessment = check_candidate_decisions(data, parts["candidates"])
        except (OSError, ValueError, KeyError) as exc:
            print(f"candidate decision check failed: {exc}")
            return 1
        _dump(os.path.join(data, "results_candidates", "_assessment.json"), assessment)
    nodes = cur.setdefault("nodes", {})
    for part in parts.values():                          # every part's nodes before any edge
        for name, ty in (part.get("nodes") or {}).items():
            nodes.setdefault(name, ty)
    for name, part in parts.items():
        c = merge_part(part, cur, ds, report)
        fs = part_files[name]
        label = fs[0] if len(fs) == 1 else f"{name} ({len(fs)} files)"
        print(f"{label}: edges +{c['edges']} (duplicates {c['edge_dups']}, left out {c['edges_skipped']}), "
              f"tests +{c['tests']} (duplicates {c['test_dups']})")
        for f in fs:
            shutil.move(os.path.join(parts_dir, f), os.path.join(done, f))
    for meta, key, n in ((cur, "total_edges", len(cur.get("edges", []))),
                         (ds, "total_perturbations", len(ds.get("perturbations", [])))):
        if key in (meta.get("metadata") or {}):
            meta["metadata"][key] = n
    _dump(cur_p, cur)
    _dump(ds_p, ds)
    _dump(rep_p, report)
    print(f"now {len(cur.get('edges', []))} edges, {len(ds.get('perturbations', []))} tests")
    for p in (cur_p, ds_p, rep_p):
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                         "validate_schema.py"), p],
                           capture_output=True, text=True)
        if r.returncode:
            print(f"schema check failed: {p}\n{(r.stdout + r.stderr)[-1500:]}")
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
