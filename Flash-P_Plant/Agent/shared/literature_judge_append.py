#!/usr/bin/env python3
"""Step 1.5: build a read-only index, then validate and append the Judge's saved proposals.

Run after step1_snapshot.py. The canonical checklist, gap audit and proposal parts
remain available for inspection. The scientific protocol is independent of any app.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import sys
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

from linking_check import usable_graph, reaching
from merge_step1_parts import EDGE_KEYS, TEST_KEYS, _next_id, _test_key
from schemas import CuratedEdgesFile, PerturbationDatasetFile


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def baseline(data):
    return (load(data / "_step1_snapshot" / "curated_edges.json"),
            load(data / "_step1_snapshot" / "perturbation_dataset.json"))


def index(data):
    cur, ds = baseline(data)
    reach = reaching(usable_graph(cur), cur["metadata"]["phenotype_node"])
    nodes = {name: {"type": ty, "in": [], "out": [], "reaches_phenotype": name in reach} for name, ty in cur["nodes"].items()}
    for edge in cur["edges"]:
        nodes[edge["s"]]["out"].append(edge["eid"])
        nodes[edge["t"]]["in"].append(edge["eid"])
    tests = {}
    for test in ds["perturbations"]:
        tests.setdefault(test["g"], []).append({k: test[k] for k in ("id", "pt", "ed", "sp", "d")})
    save(data / "literature_judge_index.json", {
        "nodes": nodes,
        "edges": [{k: e[k] for k in ("eid", "s", "t", "x", "d")} for e in cur["edges"]],
        "tests": tests,
    })


def test_identity(test):
    # Keep distinct source sentences and the encoded comparator/context in g.
    quote = re.sub(r"\s+", " ", test.get("qt", "")).strip().casefold()
    return (*_test_key(test), quote, bool(test.get("inv")))


def assemble(data):
    cur, ds = baseline(data)
    checklist = load(data / "literature_judge_checklist.json")
    audit = load(data / "literature_judge_audit.json")
    if not isinstance(checklist.get("expectations"), list) or not checklist["expectations"]:
        raise ValueError("The independent canonical checklist is missing.")
    gaps = audit.get("gaps", [])
    if not isinstance(gaps, list) or not gaps:
        raise ValueError("Save the scientific gap audit, including covered expectations.")
    expectation_ids = {item["id"] for item in checklist["expectations"]}
    if len(expectation_ids) != len(checklist["expectations"]):
        raise ValueError("Repeated checklist IDs.")
    followups = audit.get("followups", [])
    followup_ids = {item["id"] for item in followups}
    if expectation_ids & followup_ids or len(followup_ids) != len(followups):
        raise ValueError("Repeated follow-up IDs.")
    if {g.get("expectation") for g in gaps} != expectation_ids | followup_ids:
        raise ValueError("Every checklist expectation requires an audit decision.")
    if len({g["id"] for g in gaps}) != len(gaps):
        raise ValueError("Repeated gap IDs.")
    initial_edges, initial_tests = len(cur["edges"]), len(ds["perturbations"])
    previous_dois = {r["d"].lower() for r in cur["edges"] + ds["perturbations"]}
    known_ids = {r["eid"] for r in cur["edges"]} | {r["id"] for r in ds["perturbations"]}
    edge_keys = {(e["s"], e["t"], e["x"]) for e in cur["edges"]}
    test_keys = {test_identity(t) for t in ds["perturbations"]}
    refs = {}
    parts = sorted((data / "literature_judge_parts").glob("*.json"))
    edge_id = _next_id(cur["edges"], "E", "eid")
    test_id = _next_id(ds["perturbations"], "T", "id")
    for path in parts:
        part = load(path)
        for name, ty in part.get("nodes", {}).items():
            if name in cur["nodes"] and cur["nodes"][name] != ty:
                raise ValueError(f"Conflicting existing node type: {name}")
            cur["nodes"].setdefault(name, ty)
        for name, full in part.get("fn", {}).items():
            cur.setdefault("fn", {}).setdefault(name, full)
        for name, rows, keys, destination in (
            ("edge", part.get("edges", []), EDGE_KEYS, cur["edges"]),
            ("test", part.get("tests", []), TEST_KEYS, ds["perturbations"]),
        ):
            for row in rows:
                ref = row.get("ref")
                if not ref or ref in refs or not row.get("d") or not row.get("qt", "").strip():
                    raise ValueError(f"Invalid or repeated sourced proposal {ref}")
                record = {k: row[k] for k in keys if k in row}
                if name == "edge":
                    key = (record["s"], record["t"], record["x"])
                    if key in edge_keys or record.get("gap") or record["s"] == record["t"]:
                        raise ValueError(f"Duplicate, self or unsupported edge {ref}")
                    if any(n not in cur["nodes"] for n in key[:2]):
                        raise ValueError(f"Unknown endpoint in {ref}")
                    edge_keys.add(key)
                    ident = f"E{edge_id:03d}"
                    edge_id += 1
                    destination.append({"eid": ident, **record})
                else:
                    key = test_identity(record)
                    if key in test_keys:
                        raise ValueError(f"Repeated experimental record {ref}")
                    test_keys.add(key)
                    ident = f"T{test_id:03d}"
                    test_id += 1
                    destination.append({"id": ident, **record})
                refs[ref] = ident
    used = set()
    unresolved = []
    for gap in gaps:
        decision = gap.get("outcome")
        proposed = gap.get("refs", [])
        existing = gap.get("existing", [])
        if decision not in {"covered", "closed", "partial", "unresolved"} or not str(gap.get("reason", "")).strip():
            raise ValueError(f"Gap {gap['id']} lacks a final scientific decision.")
        if any(r not in refs for r in proposed) or any(r not in known_ids for r in existing):
            raise ValueError(f"Unknown references in {gap['id']}.")
        if (decision == "closed" and not proposed) or (decision == "covered" and not existing):
            raise ValueError(f"Gap {gap['id']} lacks supporting records.")
        used.update(proposed)
        if decision in {"partial", "unresolved"}:
            unresolved.append({"description": gap["description"], "reason": gap["reason"]})
    if used != set(refs):
        raise ValueError("Every appended proposal must be linked to an audited gap.")
    cur["metadata"]["total_edges"] = len(cur["edges"])
    ds["metadata"]["total_perturbations"] = len(ds["perturbations"])
    CuratedEdgesFile.model_validate(cur)
    PerturbationDatasetFile.model_validate(ds)
    new_dois = {r["d"].lower() for r in cur["edges"][initial_edges:] + ds["perturbations"][initial_tests:]}
    report = {
        "metadata": {**cur["metadata"], "judge_model": audit.get("judge_model", "Claude Sonnet"),
                     "step_1_snapshot_location": "data/_step1_snapshot/"},
        "residual_gaps_for_builder": unresolved,
        "added_summary": {"papers": len(new_dois - previous_dois), "edges": len(cur["edges"]) - initial_edges,
                          "tests": len(ds["perturbations"]) - initial_tests},
    }
    summary = {"originalEdges": initial_edges, "originalTests": initial_tests,
               "total": len(gaps), "closed": sum(g["outcome"] == "closed" for g in gaps),
               "remaining": len(unresolved), "gaps": [{**g, "addedIds": [refs[r] for r in g.get("refs", [])]} for g in gaps],
               **report["added_summary"]}
    return {"curated_edges.json": cur, "perturbation_dataset.json": ds,
            "literature_judge_report.json": report, "literature_judge_summary.json": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--index", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    data = args.net / "data"
    if args.index:
        if not (data / "literature_judge_checklist.json").exists():
            raise ValueError("Write the independent checklist first.")
        index(data)
        print("Saved literature_judge_index.json")
        return
    output = assemble(data)
    if args.verify:
        for name, expected in output.items():
            if load(data / name) != expected:
                raise ValueError(f"{name} differs from the validated Judge contributions.")
    else:
        for name, original in zip(("curated_edges.json", "perturbation_dataset.json"), baseline(data)):
            if load(data / name) not in (original, output[name]):
                raise ValueError(f"{name} changed outside the native append procedure.")
        for name, value in output.items():
            save(data / name, value)
    print(json.dumps(output["literature_judge_report.json"]["added_summary"]))


if __name__ == "__main__":
    main()
