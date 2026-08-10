#!/usr/bin/env python3
"""
Differential-regulation scan for a DUAL-PHENOTYPE Flash-P network.

For every node in the network, perturb it (KO, KD, OE) and record how BOTH
phenotype leaves respond. A regulator is:

  shared          both leaves move, same direction, similar (gain-corrected) size
  biased          both leaves move the same way, one >=2x more than the other
  trait_specific  one leaf moves (>threshold), the other does not
  antagonistic    the two leaves move in OPPOSITE directions

GAIN CORRECTION. The two readout arms do not have the same fan-in - here
Days_To_Flowering is driven by five multiplicative inhibitors while
Node_Of_Flowering_Initiation is driven by one - so the raw log2 response of one
leaf is systematically larger than the other's for EVERY perturbation. Raw
magnitudes would therefore just re-measure fan-in. Each leaf's responses are
divided by that leaf's own median absolute response before they are compared,
so the scan reports which regulators matter MORE FOR ONE TRAIT THAN THE OTHER,
relative to each trait's overall dynamic range. Direction-based classes
(antagonistic / trait_specific) need no correction.

Deterministic: uses the pipeline's own simulators (flashp_validator /
ode_validator). Nothing here is inferred by an agent.

METHOD. Default is `ode` (Hill kinetics). On networks with several
positive-feedback loops the algebraic engine's bounded-inverse inhibition
compounds and the phenotype leaves saturate at their 0 / K bounds, which
preserves the DIRECTION of a response (so validation accuracy is unaffected)
but destroys the magnitude information this scan compares. The Hill engine is
bounded and converges, so use it for magnitudes; `--method algebraic` is kept
for direction-only agreement checks.

Usage:
    python Agent/shared/differential_regulation.py <NET> [--leaves A,B]
                                                         [--method ode|algebraic]

Writes <NET>/validation/differential_regulation.json (+ .csv).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flashp_validator import FlashPSimulator, SimulationConfig  # noqa: E402
from ode_validator import ODEConfig, ODESimulator  # noqa: E402
from validation_common import load_equations  # noqa: E402

THRESHOLD = 0.05        # +-5%: same "unchanged" band the validators use
BIAS_RATIO = 2.0        # one leaf responds >= 2x the other -> biased
MODIFIERS = [("ko", 0.0), ("kd", 0.5), ("oe", 2.0)]


def direction(ratio: float, thr: float = THRESHOLD) -> str:
    if ratio > 1 + thr:
        return "up"
    if ratio < 1 - thr:
        return "dn"
    return "nc"


def log_effect(ratio: float) -> float:
    """Signed, symmetric effect size: 0 = no change, +/- = up/down."""
    return math.log2(max(ratio, 1e-9))


def classify(e1: float, e2: float, d1: str, d2: str) -> str:
    if d1 == "nc" and d2 == "nc":
        return "silent"
    if d1 != "nc" and d2 != "nc" and d1 != d2:
        return "antagonistic"
    if d1 == "nc" or d2 == "nc":
        return "trait_specific"
    a, b = abs(e1), abs(e2)
    if max(a, b) >= BIAS_RATIO * max(min(a, b), 1e-9):
        return "biased"
    return "shared"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("network_dir")
    ap.add_argument("--leaves", default=None,
                    help="comma-separated phenotype nodes (default: metadata.phenotype_nodes)")
    ap.add_argument("--method", default="ode", choices=("ode", "algebraic"))
    args = ap.parse_args()

    net_dir = Path(args.network_dir).resolve()
    net_json = json.load(open(net_dir / "network" / "network.json"))
    meta = net_json.get("metadata", {})

    if args.leaves:
        leaves = args.leaves.split(",")
    else:
        leaves = meta.get("phenotype_nodes") or [
            n["id"] for n in net_json["nodes"] if n.get("ty") == "P"
        ]
    if len(leaves) != 2:
        print(f"ERROR: need exactly 2 phenotype leaves, got {leaves}")
        return 1
    l1, l2 = leaves

    network = load_equations(str(net_dir / "network" / "algebraic_equations.json"))
    if args.method == "ode":
        ode_meta = json.load(open(net_dir / "network" / "ode_equations.json"))["metadata"]
        cfg = ODEConfig(K=ode_meta.get("K", 1.0), n=ode_meta.get("n", 2))
        sim = ODESimulator(network, cfg)
        params = {"K": cfg.K, "n": cfg.n}
    else:
        sim = FlashPSimulator(network, SimulationConfig())
        params = {"epsilon": 0.1, "K": 10.0, "damping": 0.7}
    wt = sim.get_wt_baseline()

    rows = []
    for node in [n["id"] for n in net_json["nodes"]]:
        if node in leaves:
            continue
        for label, mod in MODIFIERS:
            values, converged, iters = sim.simulate({node: mod}, {})
            r1 = values[l1] / wt[l1] if wt[l1] else float("nan")
            r2 = values[l2] / wt[l2] if wt[l2] else float("nan")
            e1, e2 = log_effect(r1), log_effect(r2)
            d1, d2 = direction(r1), direction(r2)
            rows.append({
                "node": node,
                "node_type": next(n.get("ty") for n in net_json["nodes"] if n["id"] == node),
                "perturbation": label,
                "modifier": mod,
                f"{l1}_ratio": round(r1, 4),
                f"{l2}_ratio": round(r2, 4),
                f"{l1}_direction": d1,
                f"{l2}_direction": d2,
                f"{l1}_log2": round(e1, 4),
                f"{l2}_log2": round(e2, 4),
                "converged": converged,
                "saturated": min(r1, r2) <= 1e-4 or max(r1, r2) >= 1e4,
            })

    # --- gain correction: divide each leaf by its own median |log2 response| ---
    def gain(key):
        vals = sorted(abs(r[key]) for r in rows if abs(r[key]) > 1e-9)
        return vals[len(vals) // 2] if vals else 1.0

    g1, g2 = gain(f"{l1}_log2"), gain(f"{l2}_log2")
    for r in rows:
        n1, n2 = r[f"{l1}_log2"] / g1, r[f"{l2}_log2"] / g2
        r[f"{l1}_norm"] = round(n1, 4)
        r[f"{l2}_norm"] = round(n2, 4)
        r["divergence"] = round(n1 - n2, 4)
        r["class"] = classify(n1, n2, r[f"{l1}_direction"], r[f"{l2}_direction"])

    # node-level summary: strongest divergence over the three perturbations
    per_node = {}
    for r in rows:
        cur = per_node.get(r["node"])
        if cur is None or abs(r["divergence"]) > abs(cur["divergence"]):
            per_node[r["node"]] = r
    ranked = sorted(per_node.values(), key=lambda r: -abs(r["divergence"]))

    counts = {}
    for r in ranked:
        counts[r["class"]] = counts.get(r["class"], 0) + 1

    out = {
        "metadata": {
            "flash_p_version": meta.get("flash_p_version"),
            "build_variant": meta.get("build_variant"),
            "phenotype": meta.get("phenotype"),
            "species": meta.get("species"),
            "created": meta.get("created"),
            "method": args.method,
            "parameters": params,
            "leaves": leaves,
            "direction_threshold": THRESHOLD,
            "bias_ratio": BIAS_RATIO,
            "leaf_gain": {l1: round(g1, 4), l2: round(g2, 4)},
            "leaf_dynamic_range": {
                l1: [min(r[f"{l1}_ratio"] for r in rows), max(r[f"{l1}_ratio"] for r in rows)],
                l2: [min(r[f"{l2}_ratio"] for r in rows), max(r[f"{l2}_ratio"] for r in rows)],
            },
            "description": "Per-node in-silico perturbation (KO/KD/OE) scored against both "
                           "phenotype leaves. *_log2 is the raw log2 response; *_norm is "
                           "that response divided by the leaf's own median |log2 response| "
                           "(leaf_gain), which removes the systematic size difference "
                           "between readout arms with different fan-in. divergence = "
                           "leaf1_norm - leaf2_norm; 0 means the two traits respond "
                           "equivalently.",
        },
        "class_counts": counts,
        "node_summary": ranked,
        "all_perturbations": rows,
    }

    vdir = net_dir / "validation"
    vdir.mkdir(parents=True, exist_ok=True)
    with open(vdir / "differential_regulation.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    with open(vdir / "differential_regulation.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    print(f"leaves: {l1}  |  {l2}")
    print(f"nodes scanned: {len(per_node)}   perturbations: {len(rows)}")
    print("classes:", counts)
    print(f"gain correction: {l1} /{g1:.3f}   {l2} /{g2:.3f}")
    print(f"\n{'node':<22}{'pert':<5}{(l1[:12] + ' ratio'):>19}{(l2[:12] + ' ratio'):>19}"
          f"{'divergence':>11}  class")
    for r in ranked:
        if r["class"] in ("shared", "silent"):
            continue
        print(f"{r['node']:<22}{r['perturbation']:<5}{r[f'{l1}_ratio']:>19}"
              f"{r[f'{l2}_ratio']:>19}{r['divergence']:>11}  {r['class']}"
              + ("  [saturated]" if r["saturated"] else ""))
    print(f"\nwrote {vdir / 'differential_regulation.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
