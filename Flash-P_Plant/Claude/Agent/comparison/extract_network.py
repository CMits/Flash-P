#!/usr/bin/env python3
"""FLASH-P comparison — Phase 1 data extraction.

Reads the two network directories pinned for this run and writes the compact
per-species summaries `_sp1_data.json` / `_sp2_data.json` that Phase 2's
`merge_comparison.py` consumes.

Each species is extracted independently from ITS OWN files only — nothing here
reads the other species' folder, any third network, or a finished report. The
extraction is a pure data transform, so it is a script rather than an agent:
retyping derivable content is where this pipeline's real defects have come from.

Usage:
    python Agent/comparison/extract_network.py <NET1> <NET2>
    python Agent/comparison/extract_network.py <NET1> <NET2> --work-dir <dir>
"""

from __future__ import annotations

import argparse
import json
import os
import sys

DEFAULT_WORK_DIR = os.path.join("networks", "_comparisons", "_work")

# Light short codes -> the long form the report template renders.
NODE_TYPES = {
    "G": "GENE", "H": "HORMONE", "M": "METABOLITE", "E": "ENVIRONMENT",
    "PC": "PROTEIN_COMPLEX", "R": "REGULATORY_RNA", "P": "PHENOTYPE",
    "PR": "PROCESS",
}
METHODS = ("algebraic", "ode", "rwr")


def load(path, required=True):
    if not os.path.exists(path):
        if required:
            raise SystemExit(f"ERROR: required input missing: {path}")
        return None
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if text.lstrip().startswith("#meta"):
        # Light/TOON compact file (Step 1 output since v1.1): "#meta {json}" then a
        # tab-delimited table. Read it raw (short keys), which is what this
        # extractor already expects from the JSON form.
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "shared"))
        import light_io
        return light_io._read_raw(path, light_io.kind_of(path))
    return json.loads(text)


def normalise_accuracy(raw):
    """Per COMPARISON_AGENT.md §Normalization.

    Scale is decided across ALL methods at once: a single value of exactly 1.0
    is a 100%-accurate model, not a fraction, so a per-value threshold would
    misclassify it.
    """
    methods = {m: raw[m] for m in METHODS if isinstance(raw.get(m), dict)}
    pcts = [m.get("accuracy", m.get("pct")) for m in methods.values()]
    already_pct = any(v is not None and v > 1.0 for v in pcts)

    acc = {}
    for name, m in methods.items():
        v = m.get("accuracy", m.get("pct"))
        acc[name] = {
            "pct": None if v is None else round(v if already_pct else v * 100, 4),
            "correct": m.get("correct"),
            "total": m.get("total_tested", m.get("total")),
            "kappa": m.get("kappa", m.get("cohens_kappa")),
            "mcc": m.get("mcc"),
            "failures": m.get("failures", []),
        }

    best = (raw.get("summary") or {}).get("best_method")
    if best not in acc:
        scored = {k: v["pct"] for k, v in acc.items() if v["pct"] is not None}
        best = max(scored, key=scored.get) if scored else None
    acc["best_method"] = best
    return acc


def extract(net_dir):
    net_dir = net_dir.rstrip(os.sep)
    slug = os.path.basename(net_dir).split("_")[-1]

    graph = load(os.path.join(net_dir, "network", "network.json"))
    meta = graph.get("metadata", {})
    accuracy = normalise_accuracy(
        load(os.path.join(net_dir, "validation", "accuracy_metrics.json")))
    recon = load(os.path.join(net_dir, "data",
                              "reconciled_perturbation_dataset.json"))["perturbations"]

    ann_file = load(os.path.join(net_dir, "network", "node_annotations.json"),
                    required=False)
    ann = {a["n"]: a.get("fn") or "" for a in (ann_file or {}).get("annotations", [])}

    edges = [{"s": e["s"], "t": e["t"], "x": e["x"], "d": e.get("d", "")}
             for e in graph["edges"]]
    edge_dois = {e["d"] for e in edges if e.get("d")}

    # Reconciliation drops `d`, so recover per-test DOIs from the raw dataset —
    # which also records the study species (`sp`) that the edge files do not.
    raw_tests = (load(os.path.join(net_dir, "data", "perturbation_dataset.json"),
                      required=False) or {}).get("perturbations", [])

    # doi -> [species]. Restricted to DOIs actually carried by an edge: this map
    # describes EDGE evidence, and an unsourced DOI would fail the guard anyway.
    doi_species: dict[str, list[str]] = {}
    for t in raw_tests:
        doi, sp = t.get("d"), (t.get("sp") or "").strip()
        if doi in edge_dois and sp and sp not in doi_species.setdefault(doi, []):
            doi_species[doi].append(sp)

    # Per-test DOI and study species, both keyed by test id. A test may cite a
    # DOI that refinement has since dropped from the network; that is still this
    # run's own provenance, so it is carried through and the merge widens
    # `doi_union` to cover it rather than blanking the citation here.
    test_doi = {t["id"]: t.get("d") for t in raw_tests}
    test_sp = {t["id"]: (t.get("sp") or "").strip() for t in raw_tests}

    return {
        "species_scientific": meta.get("species", ""),
        "species_common": slug,
        "species_slug": slug,
        "phenotype": meta.get("phenotype", ""),
        "total_nodes": meta.get("total_nodes", len(graph["nodes"])),
        "total_edges": meta.get("total_edges", len(edges)),
        "total_tests": len(recon),
        "nodes": [{"id": n["id"],
                   "ty": NODE_TYPES.get(n.get("ty"), n.get("ty")),
                   "fn": ann.get(n["id"]) or n.get("fn", ""),
                   "src": bool(n.get("src", False))} for n in graph["nodes"]],
        "edges": edges,
        "accuracy": accuracy,
        "doi_species": {d: sorted(v) for d, v in sorted(doi_species.items())},
        "perturbations": [{"id": t["id"], "g": t["g"], "pt": t["pt"], "ed": t["ed"],
                           "ng": t.get("ng", []), "cb": t.get("cb"),
                           "rt": t.get("rt"), "sp": test_sp.get(t["id"], ""),
                           "d": test_doi.get(t["id"])} for t in recon],
    }


def main():
    ap = argparse.ArgumentParser(description="FLASH-P comparison Phase 1 extractor.")
    ap.add_argument("net1", help="path to species 1 network directory")
    ap.add_argument("net2", help="path to species 2 network directory")
    ap.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    args = ap.parse_args()

    os.makedirs(args.work_dir, exist_ok=True)
    for net, out_name in ((args.net1, "_sp1_data.json"), (args.net2, "_sp2_data.json")):
        data = extract(net)
        with open(os.path.join(args.work_dir, out_name), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        best = data["accuracy"].get("best_method")
        pct = data["accuracy"].get(best, {}).get("pct") if best else None
        attributed = len(data["doi_species"])
        total_dois = len({e["d"] for e in data["edges"] if e.get("d")})
        print(f"{out_name}: {data['species_common']} "
              f"({data['species_scientific']}) — {data['total_nodes']}n "
              f"{data['total_edges']}e {data['total_tests']}t | "
              f"best={best} {pct}% | "
              f"evidence species known for {attributed}/{total_dois} edge DOIs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
