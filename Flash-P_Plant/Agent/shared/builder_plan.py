#!/usr/bin/env python3
"""Prepare and verify the evidence-only construction review handoffs."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import sys
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import builder_tests
import light_io


GENE_TYPES = {"GENE", "PROTEIN_COMPLEX", "REGULATORY_RNA"}
SCOPE_ACTIONS = {"native", "alias_candidate", "distinct_context", "foreign_only", "unresolved"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def input_hashes(net):
    return {name: hashlib.sha256((net / "data" / name).read_bytes()).hexdigest()
            for name in ("curated_edges.json", "builder_edge_evidence.json")}


def prepare(net):
    """Create a fixed set of molecular identities without exposing experimental outcomes."""
    _, curated, _ = builder_tests.prepare_inputs(str(net))
    incident = defaultdict(set)
    for edge in curated["edges"]:
        for endpoint in (edge["s"], edge["t"]):
            incident[endpoint].add(edge["eid"])
    names = curated.get("fn", {})
    candidates = [
        {"node": node, "type": light_io.normalise_node_type(kind),
         "full_name": names.get(node, ""), "edge_ids": sorted(incident[node])}
        for node, kind in sorted(curated["nodes"].items())
        if light_io.normalise_node_type(kind) in GENE_TYPES
    ]
    folder = net / "network"
    folder.mkdir(exist_ok=True)
    context = {"species": curated["metadata"]["species"],
               "phenotype_node": curated["metadata"]["phenotype_node"],
               "input_sha256": input_hashes(net),
               "candidates": candidates,
               "edge_ids": sorted(edge["eid"] for edge in curated["edges"])}
    save(folder / "builder_scope_context.json", context)
    return {"candidates": len(candidates), "curated_edges": len(context["edge_ids"])}


def verify_scope(net):
    """Each fixed molecular entity receives one documented decision, not a silent omission."""
    folder = net / "network"
    context = load(folder / "builder_scope_context.json")
    if context["input_sha256"] != input_hashes(net):
        raise ValueError("Construction evidence changed after the species-scope queue was prepared")
    rows = load(folder / "species_scope_review.json")["decisions"]
    expected = {row["node"] for row in context["candidates"]}
    observed = [row["node"] for row in rows]
    if len(observed) != len(set(observed)) or set(observed) != expected:
        raise ValueError(f"Species scope does not match the fixed queue: missing {sorted(expected-set(observed))}; extra {sorted(set(observed)-expected)}")
    edge_ids = set(context["edge_ids"])
    counts = {action: 0 for action in sorted(SCOPE_ACTIONS)}
    for row in rows:
        action = row.get("decision")
        if action not in SCOPE_ACTIONS or not str(row.get("reason", "")).strip():
            raise ValueError(f"Missing species-scope decision or reason: {row['node']}")
        cited = row.get("edge_ids", [])
        if not isinstance(cited, list) or not set(cited).issubset(edge_ids):
            raise ValueError(f"Unknown species-scope evidence reference: {row['node']}")
        if action == "alias_candidate" and (
                row.get("representative") not in expected - {row["node"]} or not cited):
            raise ValueError(f"Alias candidate requires another curated molecular identity and evidence: {row['node']}")
        counts[action] += 1
    result = {"candidates": len(rows), "decisions": counts}
    save(folder / "species_scope_verification.json", result)
    return result


def verify(net):
    reviewed = verify_scope(net)
    folder = net / "network"
    if not (folder / "pathway_plan.md").read_text(encoding="utf-8").strip():
        raise ValueError("Missing proposed pathway plan")
    result = {**reviewed, "pathway_plan": True, "verified": True}
    save(folder / "builder_plan_verification.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-scope", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    action = verify if args.verify else verify_scope if args.verify_scope else prepare
    print(json.dumps(action(args.net)))


if __name__ == "__main__":
    main()
