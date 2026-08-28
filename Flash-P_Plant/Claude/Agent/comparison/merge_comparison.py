#!/usr/bin/env python3
"""
Phase 2 — deterministic merge and compute for cross-species comparison.

Replaces the Phase 2 LLM agent. All operations are pure set arithmetic on
the two extractor JSON files; nothing is hallucinated.

Usage:
    python Agent/comparison/merge_comparison.py [--work-dir DIR]

Default work-dir: networks/_comparisons/_work

Reads:  {work_dir}/_sp1_data.json
        {work_dir}/_sp2_data.json

Writes: {work_dir}/_comparison_data.json
"""

import argparse
import json
import os
import sys

DEFAULT_WORK_DIR = os.path.join("networks", "_comparisons", "_work")

# Canonical short forms for perturbation type.
PT_ALIASES = {
    "knockout":        "ko",
    "knockdown":       "kd",
    "overexpression":  "oe",
    "treatment":       "trt",
    "double_knockout": "dko",
    "triple_knockout": "tko",
    "gain_of_function":"gof",
    "combination":     "cmb",
    "combined":        "cmb",
}

# Canonical forms for expected/predicted direction.
DIR_ALIASES = {
    "increase":  "increased",
    "decrease":  "decreased",
    "no_change": "unchanged",
    "no change": "unchanged",
    "higher":    "increased",
    "lower":     "decreased",
    "up":        "increased",
    "down":      "decreased",
    # Light short forms, as written by the PERTURBATION agent. These MUST be
    # mapped: the report template keys its arrow rendering off the long form
    # (dirSymbol() in comparison_template.html tests d==='increased' /
    # 'decreased'), so an unmapped short code silently renders as "— no change"
    # rather than ↑/↓.
    "dn":        "decreased",
    "nc":        "unchanged",
    "inc":       "increased",
    "dec":       "decreased",
}


def norm_pt(v: str) -> str:
    v = (v or "").strip().lower()
    return PT_ALIASES.get(v, v)


def norm_dir(v: str) -> str:
    v = (v or "").strip().lower()
    return DIR_ALIASES.get(v, v)


def unique_entry(p: dict, gene: str, pt_norm: str, ed_norm: str,
                 failures: set) -> dict:
    """
    A species-unique test in the same normalised shape as a shared one.

    The raw perturbation record carries the short direction codes and a pile of
    fields the report never shows. Emitting it verbatim pushed `up`/`dn` into
    the rendered table, where the template's arrow logic does not recognise
    them — the same defect that DIR_ALIASES exists to prevent for shared tests.
    """
    ok = p["id"] not in failures
    return {
        "gene": gene,
        "tid":  p["id"],
        "pt":   pt_norm,
        "exp":  ed_norm,
        # As for shared tests: a pass means the model predicted the expected
        # direction; a failure means we know it was wrong but not what it was.
        "pred": ed_norm if ok else None,
        "ok":   ok,
        "d":    p.get("d"),
    }


def load_json(path: str) -> dict:
    if not os.path.exists(path):
        print(f"ERROR: required file not found: {path}", file=sys.stderr)
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def detect_accuracy_scale(accuracy: dict) -> str:
    """
    Return 'pct' if values are already on the 0–100 scale, 'frac' if 0–1.

    Rule: if ANY per-method pct value exceeds 1.0, treat ALL as percentages;
    otherwise multiply all by 100. This correctly handles the edge case where
    a model scores exactly 1.0 (100%) — the old `> 1.0` threshold would have
    misidentified that as a fraction.
    """
    for method in ("algebraic", "ode", "rwr"):
        m = accuracy.get(method, {})
        if m.get("pct", 0) > 1.0:
            return "pct"
    return "frac"


def get_failures(accuracy: dict) -> set:
    """Return the set of failure test IDs for the best validation method."""
    best = accuracy.get("best_method", "algebraic")
    return set(accuracy.get(best, {}).get("failures", []))


def pert_key(p: dict) -> tuple:
    """Normalised (gene, perturbation_type, expected_direction) match key."""
    return (
        (p.get("g") or "").strip(),
        norm_pt(p.get("pt") or ""),
        norm_dir(p.get("ed") or ""),
    )


def sign_text(x) -> str:
    if x == 1:
        return "activation"
    if x == -1:
        return "inhibition"
    return f"sign={x}"


def main():
    parser = argparse.ArgumentParser(
        description="Deterministic Phase 2 merge for FLASH-P cross-species comparison."
    )
    parser.add_argument(
        "--work-dir",
        default=DEFAULT_WORK_DIR,
        help=f"Scratch directory written by Phase 1 extractors (default: {DEFAULT_WORK_DIR})",
    )
    args = parser.parse_args()
    work_dir = args.work_dir

    sp1 = load_json(os.path.join(work_dir, "_sp1_data.json"))
    sp2 = load_json(os.path.join(work_dir, "_sp2_data.json"))

    # ------------------------------------------------------------------
    # Node set-diffs
    # ------------------------------------------------------------------
    sp1_node_ids = {n["id"] for n in sp1.get("nodes", [])}
    sp2_node_ids = {n["id"] for n in sp2.get("nodes", [])}
    shared_node_set = sp1_node_ids & sp2_node_ids
    shared_nodes    = sorted(shared_node_set)
    sp1_only_nodes  = sorted(sp1_node_ids - sp2_node_ids)
    sp2_only_nodes  = sorted(sp2_node_ids - sp1_node_ids)

    # ------------------------------------------------------------------
    # Edge set-diffs  (key = "source||target")
    # ------------------------------------------------------------------
    sp1_edge_map = {f"{e['s']}||{e['t']}": e for e in sp1.get("edges", [])}
    sp2_edge_map = {f"{e['s']}||{e['t']}": e for e in sp2.get("edges", [])}
    shared_edge_set  = set(sp1_edge_map) & set(sp2_edge_map)
    shared_edges     = sorted(shared_edge_set)
    sp1_only_edges   = sorted(set(sp1_edge_map) - shared_edge_set)
    sp2_only_edges   = sorted(set(sp2_edge_map) - shared_edge_set)

    # ------------------------------------------------------------------
    # Rewiring events
    # Two sub-cases:
    #   (a) Sign reversal: same s→t edge exists in both, but x differs.
    #   (b) Structural: edge exists in only one species but BOTH nodes are
    #       shared — the two networks route the signal differently.
    # ------------------------------------------------------------------
    rewiring_events = []

    for key in shared_edges:
        e1, e2 = sp1_edge_map[key], sp2_edge_map[key]
        if e1.get("x") != e2.get("x"):
            rewiring_events.append({
                "s": e1["s"], "t": e1["t"],
                "sp1_sign": e1.get("x"),
                "sp2_sign": e2.get("x"),
                "note": (
                    f"{sign_text(e1.get('x')).capitalize()} in "
                    f"{sp1['species_common']} vs "
                    f"{sign_text(e2.get('x'))} in {sp2['species_common']}"
                ),
            })

    for key in sp1_only_edges:
        e = sp1_edge_map[key]
        if e["s"] in shared_node_set and e["t"] in shared_node_set:
            rewiring_events.append({
                "s": e["s"], "t": e["t"],
                "sp1_sign": e.get("x"),
                "sp2_sign": None,
                "note": (
                    f"Direct edge present in {sp1['species_common']} but "
                    f"absent in {sp2['species_common']} (both nodes shared)"
                ),
            })

    for key in sp2_only_edges:
        e = sp2_edge_map[key]
        if e["s"] in shared_node_set and e["t"] in shared_node_set:
            rewiring_events.append({
                "s": e["s"], "t": e["t"],
                "sp1_sign": None,
                "sp2_sign": e.get("x"),
                "note": (
                    f"Direct edge present in {sp2['species_common']} but "
                    f"absent in {sp1['species_common']} (both nodes shared)"
                ),
            })

    # ------------------------------------------------------------------
    # Perturbation matching
    # ------------------------------------------------------------------
    sp1_failures = get_failures(sp1.get("accuracy", {}))
    sp2_failures = get_failures(sp2.get("accuracy", {}))

    sp1_pert_map: dict[tuple, dict] = {}
    for p in sp1.get("perturbations", []):
        sp1_pert_map[pert_key(p)] = p

    sp2_pert_map: dict[tuple, dict] = {}
    for p in sp2.get("perturbations", []):
        sp2_pert_map[pert_key(p)] = p

    shared_tests    = []
    divergent_tests = []
    shared_failures = []
    sp1_unique_tests = []
    sp2_unique_tests = []

    all_keys = sorted(set(sp1_pert_map) | set(sp2_pert_map), key=lambda x: x[0])

    for k in all_keys:
        gene, pt_norm, ed_norm = k
        in_sp1 = k in sp1_pert_map
        in_sp2 = k in sp2_pert_map

        if in_sp1 and in_sp2:
            p1, p2 = sp1_pert_map[k], sp2_pert_map[k]
            m_ok = p1["id"] not in sp1_failures
            c_ok = p2["id"] not in sp2_failures
            # When a test passes the model predicted the expected direction.
            # When it fails we know the prediction was wrong but not what it was.
            m_pred = ed_norm if m_ok else None
            c_pred = ed_norm if c_ok else None
            # Both species' citations are carried, not just one. A test shared
            # by the two networks is usually backed by the same paper, but not
            # always: species-specific field trials (GA, temperature, nitrogen)
            # reach the same conclusion from different literature, and showing
            # one species' DOI for both would misattribute the other's evidence.
            # extract_network.py has already nulled any DOI that is on no edge.
            entry = {
                "gene":   gene,
                "pt":     pt_norm,
                "m_tid":  p1["id"],
                "c_tid":  p2["id"],
                "m_pred": m_pred,
                "c_pred": c_pred,
                "exp":    ed_norm,
                "m_ok":   m_ok,
                "c_ok":   c_ok,
                "m_d":    p1.get("d"),
                "c_d":    p2.get("d"),
            }
            shared_tests.append(entry)
            # Divergent: one passes, one fails (predictions demonstrably differ).
            if m_ok != c_ok:
                divergent_tests.append(entry)
            if not m_ok and not c_ok:
                shared_failures.append(entry)
        elif in_sp1:
            sp1_unique_tests.append(unique_entry(sp1_pert_map[k], gene, pt_norm,
                                                ed_norm, sp1_failures))
        else:
            sp2_unique_tests.append(unique_entry(sp2_pert_map[k], gene, pt_norm,
                                                 ed_norm, sp2_failures))

    # ------------------------------------------------------------------
    # DOI union — every DOI this run's own inputs cite, from edge provenance
    # AND from the perturbation records. The guard uses it as the allow-list
    # for citations, so a paper backing a test but no surviving edge still
    # counts as sourced; anything outside it came from another report or recall.
    # ------------------------------------------------------------------
    def dois_of(sp):
        return ({e["d"] for e in sp.get("edges", []) if e.get("d")}
                | {p["d"] for p in sp.get("perturbations", []) if p.get("d")})

    doi_union = sorted(dois_of(sp1) | dois_of(sp2))

    # ------------------------------------------------------------------
    # Write output
    # ------------------------------------------------------------------
    out = {
        "sp1":              sp1,
        "sp2":              sp2,
        "shared_nodes":     shared_nodes,
        "sp1_only_nodes":   sp1_only_nodes,
        "sp2_only_nodes":   sp2_only_nodes,
        "shared_edges":     shared_edges,
        "sp1_only_edges":   sp1_only_edges,
        "sp2_only_edges":   sp2_only_edges,
        "rewiring_events":  rewiring_events,
        "shared_tests":     shared_tests,
        "divergent_tests":  divergent_tests,
        "sp1_unique_tests": sp1_unique_tests,
        "sp2_unique_tests": sp2_unique_tests,
        "shared_failures":  shared_failures,
        "doi_union":        doi_union,
    }

    out_path = os.path.join(work_dir, "_comparison_data.json")
    os.makedirs(work_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)

    print(f"Written: {out_path}")
    print(f"  Nodes  — shared: {len(shared_nodes)}, SP1-only: {len(sp1_only_nodes)}, SP2-only: {len(sp2_only_nodes)}")
    print(f"  Edges  — shared: {len(shared_edges)}, SP1-only: {len(sp1_only_edges)}, SP2-only: {len(sp2_only_edges)}")
    print(f"  Rewiring events: {len(rewiring_events)}")
    print(f"  Perturbations — shared: {len(shared_tests)} (divergent: {len(divergent_tests)}, both-fail: {len(shared_failures)})")
    print(f"                  SP1-unique: {len(sp1_unique_tests)}, SP2-unique: {len(sp2_unique_tests)}")
    print(f"  DOI union: {len(doi_union)} unique DOIs")


if __name__ == "__main__":
    main()
