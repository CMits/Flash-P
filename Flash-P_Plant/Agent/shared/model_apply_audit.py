#!/usr/bin/env python3
"""Retain the pre-revision model and verify every Judge suggestion is adjudicated."""
import argparse
import json
import shutil
from pathlib import Path

import sys
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

from model_judge_audit import load, save, equation_alignment

MODEL_FILES = ("network.json", "algebraic_equations.json", "ode_equations.json",
               "node_annotations.json", "build_story.md", "build_decisions.md", "_build_network.py")


def prepare(net):
    folder = net / "network"
    prior = folder / "apply_prior"
    prior.mkdir(exist_ok=True)
    for name in MODEL_FILES:
        if (folder / name).exists() and not (prior / name).exists():
            shutil.copy2(folder / name, prior / name)
    return load(folder / "judge_review_iteration_1.json")["suggestions"]


def verify(net):
    folder = net / "network"
    prior = load(folder / "apply_prior/network.json")
    current = load(folder / "network.json")
    review = load(folder / "judge_review_iteration_1.json")
    decisions = load(folder / "judge_apply_decisions.json")["decisions"]
    expected = set(range(1, len(review["suggestions"]) + 1))
    if len(decisions) != len(expected) or {row["suggestion"] for row in decisions} != expected:
        raise ValueError("Every original suggestion must have exactly one decision")
    curated = {row["eid"]: row for row in load(net / "data/curated_edges.json")["edges"]}
    for row in decisions:
        suggestion = review["suggestions"][row["suggestion"] - 1]
        if row.get("decision") not in {"applied", "partial", "retained", "deferred"} or not str(row.get("reason", "")).strip():
            raise ValueError(f"Invalid decision for suggestion {row['suggestion']}")
        if not set(row.get("edge_ids", [])).issubset(curated):
            raise ValueError("Unknown evidence reference")
        if suggestion["type"] == "literature_gap" and row["decision"] not in {"deferred", "retained"}:
            raise ValueError("Literature gaps require new independently verified evidence")
    def identity(edge):
        return edge["eid"], edge["s"], edge["t"], edge["x"], edge["d"]
    before = {identity(edge) for edge in prior["edges"]}
    after = {identity(edge) for edge in current["edges"]}
    newly_used = {edge[0] for edge in after} - {edge[0] for edge in before}
    permitted = {eid for item in review["suggestions"] for eid in item.get("edge_ids", [])}
    if newly_used - permitted:
        raise ValueError(f"New edges outside Judge suggestions: {sorted(newly_used - permitted)}")
    for eid, source, target, sign, doi in after:
        if eid not in curated or sign != curated[eid]["x"] or doi.lower() != curated[eid]["d"].lower():
            raise ValueError(f"Invalid curated evidence for {eid}")
    changed = {edge[0] for edge in before ^ after}
    explained = {eid for row in decisions for eid in row.get("edge_ids", [])}
    if changed - explained:
        raise ValueError(f"Unexplained model relationship edits: {sorted(changed - explained)}")
    alignment = equation_alignment(net, current)
    if len(alignment) != 3 or any(item["node_mismatches"] or item["duplicate_nodes"] for item in alignment.values()):
        raise ValueError("Model equations and annotations must match the revised topology")
    result = {"decisions": len(decisions), "before_nodes": len(prior["nodes"]),
              "after_nodes": len(current["nodes"]), "before_edges": len(before), "after_edges": len(after),
              "added": sorted(after - before), "removed": sorted(before - after), "alignment": alignment}
    save(folder / "judge_apply_verification.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(args.net) if args.verify else {"suggestions": len(prepare(args.net))}))
