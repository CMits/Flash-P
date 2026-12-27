"""
Step 1 finish — apply a batch of edits to the two Step 1 files in one call.

    python Agent/shared/step1_edit.py <NET> <edits.json>

``edits.json`` (every key optional):

    {"remove_edges": ["E012"],
     "merge_edges":  {"E120": "E045"},
     "remove_tests": ["T044"],
     "set_edges":    {"E045": {"x": -1}},
     "set_tests":    {"T011": {"ed": "dn", "inv": true}, "T020": {"sp": "Oryza sativa"}},
     "remove_nodes": ["OsOLD1"]}

- ``merge_edges`` removes each key edge and points what referred to it at the value edge (the
  edge kept); ``remove_edges`` and ``remove_tests`` remove records. ``data/step1_report.json``
  follows: a removed test leaves every ``tests`` and ``accepted`` list, a removed edge every
  ``linking_edges`` list, a merged edge is replaced there by the edge kept.
- ``set_edges`` and ``set_tests`` set fields of a record; ``null`` removes the field. Only the
  fields the records have are accepted (edges ``s t x d qt gap``; tests ``g pt ed sp d qt inv``).
- ``remove_nodes`` removes nodes no remaining edge uses.

When a Finish review ledger exists, preserve the original files under ``data/finish_prior/``.
Run with ``--verify`` to compare the current files against the recorded edit batch applied to
those originals without writing any files.

All or nothing: an unknown ID, a field the records do not have, an edge end that is not a node,
a node still in use, or a result the schemas reject changes nothing (exit 1). The written files
are then checked again with ``validate_schema.py``. Prints one summary line.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from typing import List

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from merge_step1_parts import EDGE_KEYS, TEST_KEYS, _dump, _load      # noqa: E402
from pydantic import ValidationError                                  # noqa: E402
from schemas import CuratedEdgesFile, PerturbationDatasetFile, Step1ReportFile  # noqa: E402

ORDER = ("remove_edges", "merge_edges", "remove_tests", "set_edges", "set_tests", "remove_nodes")


def apply(edits: dict, cur: dict, ds: dict, report: dict) -> List[str]:
    """Apply in place; returns the problems (nothing should be written when there are any)."""
    problems = [f"unknown key {k}" for k in edits if k not in ORDER]
    edges = {e["eid"]: e for e in cur.get("edges", [])}
    tests = {t["id"]: t for t in ds.get("perturbations", [])}
    merge = dict(edits.get("merge_edges") or {})
    gone_e = set(edits.get("remove_edges") or []) | set(merge)
    gone_t = set(edits.get("remove_tests") or [])
    for i in sorted(gone_e | set(merge.values()) | set(edits.get("set_edges") or {})):
        if i not in edges:
            problems.append(f"no edge {i}")
    for i in sorted(gone_t | set(edits.get("set_tests") or {})):
        if i not in tests:
            problems.append(f"no test {i}")
    for keep in merge.values():
        if keep in gone_e:
            problems.append(f"edge {keep} is kept by a merge and also removed")
    for kind, allowed in (("set_edges", EDGE_KEYS), ("set_tests", TEST_KEYS)):
        for i, fields in (edits.get(kind) or {}).items():
            problems += [f"{i}: no field {f}" for f in fields if f not in allowed]
    if problems:
        return problems

    cur["edges"] = [e for e in cur.get("edges", []) if e["eid"] not in gone_e]
    ds["perturbations"] = [t for t in ds.get("perturbations", []) if t["id"] not in gone_t]
    for kind, recs in (("set_edges", edges), ("set_tests", tests)):
        for i, fields in (edits.get(kind) or {}).items():
            for f, v in fields.items():
                if v is None:
                    recs[i].pop(f, None)
                else:
                    recs[i][f] = v
    for e in cur["edges"]:
        for end in (e["s"], e["t"]):
            if end not in cur.get("nodes", {}):
                problems.append(f"edge {e['eid']}: {end} is not a node")
    used = {e["s"] for e in cur["edges"]} | {e["t"] for e in cur["edges"]}
    for n in edits.get("remove_nodes") or []:
        if n in used:
            problems.append(f"node {n} is still used by an edge")
        elif n not in cur.get("nodes", {}):
            problems.append(f"no node {n}")
        else:
            del cur["nodes"][n]
            (cur.get("fn") or {}).pop(n, None)
    if problems:
        return problems

    def fix(ids: List[str]) -> List[str]:
        out = []
        for x in ids:
            x = merge.get(x, x)
            if x not in gone_t and (x not in gone_e or x in merge.values()) and x not in out:
                out.append(x)
        return out

    for q in report.get("discovery_queries") or []:
        q["tests"] = fix(q.get("tests") or [])
    for g in report.get("new_genes") or []:
        g["tests"] = fix(g.get("tests") or [])
        g["linking_edges"] = fix(g.get("linking_edges") or [])
    if report.get("fulltext"):
        report["fulltext"]["accepted"] = fix(report["fulltext"].get("accepted") or [])
    for meta, key, n in ((cur, "total_edges", len(cur["edges"])), (ds, "total_perturbations", len(ds["perturbations"]))):
        if key in (meta.get("metadata") or {}):
            meta["metadata"][key] = n
    return []


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    ap.add_argument("edits", help="the edits JSON file")
    ap.add_argument("--verify", action="store_true", help="compare the saved files to the batch applied to finish_prior without writing")
    args = ap.parse_args(argv)
    data = os.path.join(args.net, "data")
    cur_p, ds_p = os.path.join(data, "curated_edges.json"), os.path.join(data, "perturbation_dataset.json")
    rep_p = os.path.join(data, "step1_report.json")
    cur, ds = _load(cur_p), _load(ds_p)
    report = _load(rep_p) if os.path.isfile(rep_p) else {}
    try:
        edits = _load(args.edits)
    except (OSError, ValueError) as exc:
        print(f"{args.edits}: cannot be read ({exc}); nothing changed")
        return 1
    archive = os.path.join(data, "finish_prior")
    files = (cur_p, ds_p, rep_p)
    if args.verify:
        try:
            previous = [_load(os.path.join(archive, os.path.basename(path))) for path in files]
        except (OSError, ValueError) as exc:
            print(f"Cannot read the original Finish archive: {exc}")
            return 1
        problems = apply(edits, *previous)
        if problems or previous != [cur, ds, report]:
            print("The saved Finish files do not match the recorded batch: " + "; ".join(problems))
            return 1
        print("Finish files match the recorded batch and archived original.")
        return 0
    n_e, n_t = len(cur.get("edges", [])), len(ds.get("perturbations", []))
    problems = apply(edits, cur, ds, report)
    if not problems:                     # validate before anything is written
        for model, file_data, name in ((CuratedEdgesFile, cur, "curated_edges.json"),
                                  (PerturbationDatasetFile, ds, "perturbation_dataset.json"),
                                  (Step1ReportFile, report, "step1_report.json")):
            if file_data is report and not report:
                continue
            try:
                model.model_validate(file_data)
            except ValidationError as exc:
                problems += [f"{name}: {'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
    if problems:
        print("nothing changed:\n" + "\n".join(f"  {p}" for p in problems))
        return 1
    if os.path.isfile(os.path.join(data, "step1_finish_review.json")):
        os.makedirs(archive, exist_ok=True)
        for path in files:
            saved = os.path.join(archive, os.path.basename(path))
            if not os.path.exists(saved):
                shutil.copyfile(path, saved)
    _dump(cur_p, cur)
    _dump(ds_p, ds)
    if report:
        _dump(rep_p, report)
    print(f"edges -{n_e - len(cur['edges'])}, tests -{n_t - len(ds['perturbations'])}, "
          f"{sum(len(v) for v in (edits.get('set_edges') or {}).values()) + sum(len(v) for v in (edits.get('set_tests') or {}).values())} field(s) set; "
          f"now {len(cur['edges'])} edges, {len(ds['perturbations'])} tests")
    status = 0
    for p in (cur_p, ds_p) + ((rep_p,) if report else ()):
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                         "validate_schema.py"), p], capture_output=True, text=True)
        if r.returncode:
            print(f"schema check failed: {p}\n{(r.stdout + r.stderr)[-1500:]}")
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
