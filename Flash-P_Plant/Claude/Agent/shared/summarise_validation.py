#!/usr/bin/env python3
"""
Roll the three validator result files up into the Step-4 summary files.

    accuracy_metrics.json    per-method accuracy / kappa / MCC / failures
    method_comparison.json   ranked method comparison + best method
    failure_analysis.json    one entry per failing test, per method

Everything is derived from the validator outputs - no numbers are retyped.
Failure *explanations* are read from an optional JSON side-file so the
biological reasoning stays reviewable and is not invented here:

    python Agent/shared/summarise_validation.py <NET> [--explanations FILE]

Networks whose tests carry a per-test `phenotype_node` (dual-phenotype merges)
also get a `per_phenotype` breakdown in every file.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

METHODS = [
    ("algebraic", "script_validation_results.json"),
    ("ode", "ode_validation_results.json"),
    ("rwr", "rwr_validation_results.json"),
]

STRENGTHS = {
    "algebraic": ("Deterministic closed form, directly interpretable "
                  "(activation x inhibition x modifier); no free parameters."),
    "ode": ("Hill kinetics keep every term bounded, so deep cascades and "
            "feedback loops converge; K/n swept for the best fit."),
    "rwr": ("Topology only - insensitive to equation form, so it is the "
            "cleanest check that the wiring itself carries the signal."),
}
WEAKNESSES = {
    "algebraic": ("Bounded-inverse inhibition compounds through long cascades, so "
                  "leaves with many inhibitors saturate and feedback loops can "
                  "fail to converge."),
    "ode": "Two free parameters (K, n); magnitudes depend on them.",
    "rwr": ("No notion of magnitude or of gene dosage: KO and KD of the same node "
            "differ only in scale, so 'unchanged' is hard to predict."),
}


def load(p):
    with open(p) as f:
        return json.load(f)


def method_block(res, extra):
    m = res["metrics"]
    det = res["detailed_results"]
    conv = [r for r in det if "converged" in r]
    block = {
        "accuracy": m["overall_accuracy"],
        "correct": m["correct"],
        "total_tested": m["total"],
        "kappa": m.get("cohens_kappa", 0.0),
        "mcc": m.get("mcc", 0.0),
        "failures": [r["test_id"] for r in det if not r["correct"]],
    }
    if conv:
        block["convergence_rate"] = round(
            100.0 * sum(1 for r in conv if r["converged"]) / len(conv), 1)
    ci = m.get("ci_95") or res.get("summary", {}).get("ci_95")
    if ci:
        block["ci_95"] = ci
    block.update(extra)
    return block


def per_phenotype(det):
    out = defaultdict(lambda: {"correct": 0, "total": 0, "failures": []})
    for r in det:
        leaf = r.get("phenotype_node") or "phenotype"
        out[leaf]["total"] += 1
        if r["correct"]:
            out[leaf]["correct"] += 1
        else:
            out[leaf]["failures"].append(r["test_id"])
    for v in out.values():
        v["accuracy"] = round(100.0 * v["correct"] / v["total"], 1) if v["total"] else 0.0
    return dict(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("network_dir")
    ap.add_argument("--explanations", default=None,
                    help="JSON: {test_id: {category, explanation, fixable, fix_strategy}}")
    args = ap.parse_args()

    net = Path(args.network_dir).resolve()
    vdir = net / "validation"
    meta_src = load(net / "network" / "network.json")["metadata"]
    meta = {k: meta_src.get(k, "") for k in
            ("flash_p_version", "build_variant", "phenotype", "species", "created")}
    recon = {t["id"]: t for t in
             load(net / "data" / "reconciled_perturbation_dataset.json")["perturbations"]}
    expl = load(args.explanations) if args.explanations else {}

    results, blocks, splits = {}, {}, {}
    for name, fname in METHODS:
        res = load(vdir / fname)
        results[name] = res
        extra = {}
        if name == "ode":
            extra = {"best_K": res["parameters"].get("K"), "best_n": res["parameters"].get("n")}
        if name == "rwr":
            extra = {"best_alpha": res.get("best_alpha", res["parameters"].get("alpha"))}
        blocks[name] = method_block(res, extra)
        splits[name] = per_phenotype(res["detailed_results"])

    total = blocks["algebraic"]["total_tested"]
    acc = {"metadata": meta,
           "tests": {"total": total, "tested": total, "skipped": 0},
           **blocks,
           "per_phenotype": splits}
    json.dump(acc, open(vdir / "accuracy_metrics.json", "w"), indent=2)

    ranked = sorted(blocks.items(), key=lambda kv: (-kv[1]["accuracy"], -kv[1]["kappa"]))
    comparison = [{
        "method": name,
        "accuracy": b["accuracy"], "kappa": b["kappa"], "mcc": b["mcc"],
        "convergence_rate": b.get("convergence_rate"),
        "best_params": (f"K={b['best_K']}, n={b['best_n']}" if name == "ode" else
                        f"alpha={b['best_alpha']}" if name == "rwr" else "none (fixed)"),
        "strengths": STRENGTHS[name], "weaknesses": WEAKNESSES[name],
        "failures": b["failures"],
    } for name, b in blocks.items()]
    json.dump({
        "metadata": meta,
        "summary": {
            "best_method": ranked[0][0],
            "best_accuracy": ranked[0][1]["accuracy"],
            "ranking": [n for n, _ in ranked],
            "agreement": {
                "failed_by_all_three": sorted(
                    set(blocks["algebraic"]["failures"])
                    & set(blocks["ode"]["failures"]) & set(blocks["rwr"]["failures"])),
                "failed_by_one_only": sorted(
                    t for t in set().union(*(set(b["failures"]) for b in blocks.values()))
                    if sum(t in b["failures"] for b in blocks.values()) == 1),
            },
            "per_phenotype": {m: {leaf: v["accuracy"] for leaf, v in s.items()}
                              for m, s in splits.items()},
        },
        "comparison": comparison,
    }, open(vdir / "method_comparison.json", "w"), indent=2)

    failures = []
    for name, _ in METHODS:
        for r in results[name]["detailed_results"]:
            if r["correct"]:
                continue
            t = recon.get(r["test_id"], {})
            e = expl.get(r["test_id"], {})
            failures.append({
                "test_id": r["test_id"],
                "method": name,
                "gene": t.get("g", r.get("gene", "")),
                "perturbation_type": r.get("perturbation_type", ""),
                "expected_direction": r["expected_direction"],
                "predicted_direction": r["predicted_direction"],
                "phenotype_node": r.get("phenotype_node", ""),
                "ratio": r.get("ratio"),
                "category": e.get("category", "unclassified"),
                "explanation": e.get("explanation", ""),
                "evidence": e.get("evidence", ""),
                "fixable": e.get("fixable", False),
                "fix_strategy": e.get("fix_strategy", ""),
            })
    json.dump({
        "metadata": meta,
        "failures": failures,
        "summary": {
            "total_failures": len(failures),
            "unique_tests": len({f["test_id"] for f in failures}),
            "by_method": {n: len(blocks[n]["failures"]) for n, _ in METHODS},
            "by_category": {c: sum(1 for f in failures if f["category"] == c)
                            for c in sorted({f["category"] for f in failures})},
            "per_phenotype": splits,
        },
    }, open(vdir / "failure_analysis.json", "w"), indent=2)

    print(f"best method: {ranked[0][0]} ({ranked[0][1]['accuracy']}%)")
    for name, b in blocks.items():
        leaves = "  ".join(f"{k}={v['accuracy']}%" for k, v in splits[name].items())
        print(f"  {name:<10} {b['accuracy']:>5}%  kappa={b['kappa']:<7} {leaves}")
    print(f"wrote accuracy_metrics.json, method_comparison.json, failure_analysis.json -> {vdir}")


if __name__ == "__main__":
    main()
