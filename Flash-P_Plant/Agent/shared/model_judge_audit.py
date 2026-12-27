#!/usr/bin/env python3
"""Prepare and validate the Model Judge's evidence-only biological review."""
import argparse
import json
from collections import defaultdict
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def equation_alignment(net, model):
    """Check signed input lists and annotations without reading any experimental data."""
    expected = {node["id"]: {"a": set(), "inh": set()} for node in model["nodes"]}
    for edge in model["edges"]:
        expected[edge["t"]]["a" if edge["x"] == 1 else "inh"].add(edge["s"])
    result = {}
    for name in ("algebraic_equations.json", "ode_equations.json", "node_annotations.json"):
        path = net / "network" / name
        if not path.exists():
            continue
        annotations = name == "node_annotations.json"
        rows = load(path)["annotations" if annotations else "equations"]
        indexed = {row["n"]: row for row in rows}
        mismatches = set(expected) ^ set(indexed)
        if not annotations:
            for node in set(expected) & set(indexed):
                if any(set(indexed[node].get(key) or []) != values for key, values in expected[node].items()):
                    mismatches.add(node)
        result[name] = {"records": len(rows), "node_mismatches": sorted(mismatches), "duplicate_nodes": len(rows)-len(indexed)}
    return result


def prepare(net):
    curated = load(net / "data/curated_edges.json")
    model = load(net / "network/network.json")
    used = {edge["eid"] for edge in model["edges"]}
    incident = defaultdict(set)
    for edge in curated["edges"]:
        for endpoint in (edge["s"], edge["t"]):
            incident[endpoint].add(edge["eid"])
    native_names = set()
    nodes = []
    for node in model["nodes"]:
        names = [node["id"], *(node.get("al") or []), *(node.get("mb") or [])]
        native_names.update(names)
        relevant = set().union(*(incident[name] for name in names))
        model_ids = {e["eid"] for e in model["edges"] if node["id"] in (e["s"], e["t"])}
        nodes.append({"node": node["id"], "mapped_names": names, "curated_edges": sorted(relevant),
                      "model_edges": sorted(model_ids), "omitted_edges": sorted(relevant - used),
                      "coverage": round(len(model_ids & relevant) / len(relevant), 3) if relevant else None})
    omitted_major = [{"node": name, "curated_edges": sorted(ids)} for name, ids in sorted(incident.items())
                     if name not in native_names and len(ids) >= 5]
    context = {"model_nodes": nodes, "omitted_major_nodes": omitted_major,
               "unused_edge_ids": sorted({e["eid"] for e in curated["edges"]} - used),
               "model_edge_ids": sorted(used), "equation_alignment": equation_alignment(net, model)}
    evidence_path = net / "data/evidence.json"
    if evidence_path.exists():
        evidence = load(evidence_path)
        context["edge_evidence"] = [
            {**{key: row.get(key) for key in ("eid", "doi", "s", "t", "x", "judgement", "verification", "judgement_reason", "quote_locator", "quote_source_text", "evidence", "species")},
             "reader": {key: (row.get("reader") or {}).get(key) for key in ("species", "identity_match", "own_result", "evidence_basis", "orientation", "note")}}
            for row in evidence.get("edges", [])
        ]
    save(net / "network/judge_context.json", context)
    return context


def verify_parts(net):
    """Validate independent node and unused-edge decisions before pathway synthesis."""
    folder = net / "network"
    context = load(folder / "judge_context.json")
    nodes = load(folder / "judge_node_audit.json")["nodes"]
    omitted = load(folder / "judge_edge_audit.json")["edges"]
    expected_nodes = {row["node"] for row in context["model_nodes"] + context["omitted_major_nodes"]}
    expected_edges = set(context["unused_edge_ids"])
    edge_ids = expected_edges | set(context["model_edge_ids"])

    def check_rows(rows, key, expected, statuses):
        ids = [row[key] for row in rows]
        if len(ids) != len(set(ids)) or set(ids) != expected:
            raise ValueError(f"{key} decisions do not match fixed review queue: missing {sorted(expected-set(ids))}; extra {sorted(set(ids)-expected)}")
        for row in rows:
            if row.get("status") not in statuses or not str(row.get("reason", "")).strip():
                raise ValueError(f"Missing scientific decision for {row[key]}")
            if not set(row.get("edge_ids", [])).issubset(edge_ids):
                raise ValueError(f"Unknown curated citation for {row[key]}")

    check_rows(nodes, "node", expected_nodes, {"appropriate", "concern", "deferred"})
    check_rows(omitted, "eid", expected_edges, {"defensible", "reconsider", "unresolved"})
    return {"nodes": len(nodes), "unused_edges": len(omitted)}


def verify(net):
    parts = verify_parts(net)
    folder = net / "network"
    context = load(folder / "judge_context.json")
    edge_ids = set(context["unused_edge_ids"]) | set(context["model_edge_ids"])
    pathways = load(folder / "judge_pathway_audit.json")["pathways"]
    review = load(folder / "judge_review_iteration_1.json")
    if not pathways or any(not row.get("pathway") or not row.get("reason") or row.get("status") not in {"coherent", "concern", "unresolved"} or not set(row.get("edge_ids", [])).issubset(edge_ids) for row in pathways):
        raise ValueError("Missing or invalid pathway audit")
    kinds = {"add_edge", "add_node", "remove_edge", "restructure_pathway", "composite_split", "composite_merge", "alias_merge", "literature_gap"}
    for row in review["suggestions"]:
        if row.get("type") not in kinds or row.get("priority") not in {"high", "medium", "low"} or not row.get("description"):
            raise ValueError("Invalid suggestion")
        cited = row.get("edge_ids", [])
        if not set(cited).issubset(edge_ids) or (row["type"] in {"add_edge", "add_node", "remove_edge"} and not cited):
            raise ValueError("A suggestion has missing or unknown curated edge references")
    alignment = equation_alignment(net, load(folder / "network.json"))
    if any(item["node_mismatches"] or item["duplicate_nodes"] for item in alignment.values()):
        raise ValueError("The fixed model has mismatched equation or annotation records")
    verdict = "iterate" if any(row["priority"] in {"high", "medium"} for row in review["suggestions"]) else "approved"
    if review["verdict"] != verdict:
        raise ValueError("Verdict does not match suggestion priorities")
    return {**parts, "pathways": len(pathways), "suggestions": len(review["suggestions"]), "verdict": verdict}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--verify-parts", action="store_true")
    args = parser.parse_args()
    if args.verify:
        result = verify(args.net)
        save(args.net / "network/judge_verification.json", result)
        print(json.dumps(result))
    elif args.verify_parts:
        result = verify_parts(args.net)
        save(args.net / "network/judge_parts_verification.json", result)
        print(json.dumps(result))
    else:
        context = prepare(args.net)
        print(f"Prepared {len(context['model_nodes'])} model nodes, {len(context['omitted_major_nodes'])} omitted major nodes, {len(context['unused_edge_ids'])} unused relationships for blind review.")


if __name__ == "__main__":
    main()
