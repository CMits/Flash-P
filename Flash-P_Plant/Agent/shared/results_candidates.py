"""
Step 1 *Results reading*, part 3 — the results readers' candidate tests as one compact table.

    python Agent/shared/results_candidates.py <NET>

Reads ``data/results_candidates/<doi_slug>.json`` (one per paper, written by the
``flashp-results-reader`` subagents; ``<doi_slug>.txt.json`` is read too) and the matching
``data/results_text/<doi_slug>.txt``.
Numbers every candidate (C001, C002 …) and drops those whose ``qt`` is not in the paper's
Results or figure legends character for character (case, spacing and quote/dash styles
forgiven, as in Step 1.6), and natural-allele associations, which are not perturbation tests.
An exact repeated contrast and quotation is marked ``[already T0xx]``.
Other possible overlaps are available for scientific assessment.

Prints the kept candidates, one per line with the full ``qt`` to copy, the drop counts, and any
Results file that has no candidates file yet. Writes ``data/results_candidates/_table.json``.
Exit status 1 when a Results file has not been read yet, else 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from typing import List, Set

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import light_io                                        # noqa: E402
from provenance import aliases_for                     # noqa: E402
from provenance.ground import norm                     # noqa: E402
from provenance.litapi import bare_doi                 # noqa: E402

CAND_DIR = "results_candidates"
TEXT_DIR = "results_text"
EXCLUDED_TYPES = {"natural_allele"}
PERTURBATION_TYPES = {"knockout", "knockdown", "overexpression", "gain_of_function",
                      "loss_of_function", "double_knockout", "triple_knockout", "double_mutant",
                      "mutant", "treatment", "rescue", "combined", "epistasis"}
REQUIRED_TEXT = ("g", "pt", "ed", "sp", "compared_with", "measured", "qt")


def candidate_valid(candidate: dict) -> bool:
    return (all(isinstance(candidate.get(key), str) and candidate[key].strip() for key in REQUIRED_TEXT)
            and candidate["pt"] in PERTURBATION_TYPES
            and candidate["ed"] in {"up", "dn", "nc"}
            and isinstance(candidate.get("inv"), bool))


def gene_keys(g: str) -> Set[str]:
    """Lower-case names a test's ``g`` could share with another test of the same gene."""
    keys: Set[str] = set()
    for part in re.split(r"\s*\+\s*", g or ""):
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9;.\-]*\d[A-Za-z0-9;.\-]*|[A-Z]{2,}[A-Za-z0-9]*", part):
            keys |= {a.lower() for a in aliases_for(tok)}
    return keys


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    args = ap.parse_args(argv)
    data = os.path.join(args.net, "data")
    cand_dir, text_dir = os.path.join(data, CAND_DIR), os.path.join(data, TEXT_DIR)
    texts = sorted(f for f in os.listdir(text_dir) if f.endswith(".txt")) if os.path.isdir(text_dir) else []
    existing = light_io.load(os.path.join(data, "perturbation_dataset.json")).get("perturbations", [])
    by_doi = {}
    for t in existing:
        by_doi.setdefault(bare_doi(light_io.get_doi(t)).lower(), []).append(t)

    rows, unread, bad = [], [], []
    for txt in texts:
        slug = txt[:-4]
        path = os.path.join(cand_dir, f"{slug}.json")
        if not os.path.isfile(path):                 # a reader may keep the .txt in the name
            path = os.path.join(cand_dir, f"{txt}.json")
        if not os.path.isfile(path):
            unread.append(txt)
            continue
        text = open(os.path.join(text_dir, txt), encoding="utf-8").read()
        doi = bare_doi(text.splitlines()[0].replace("DOI:", "").strip())
        try:
            with open(path, encoding="utf-8") as handle:
                document = json.load(handle)
            if not isinstance(document, dict) or bare_doi(document.get("doi", "")) != doi:
                raise ValueError("Candidate file has a mismatched DOI.")
            cands = document["tests"]
            if not isinstance(cands, list) or any(not isinstance(candidate, dict) for candidate in cands):
                raise ValueError("Candidate file requires a list of objects.")
        except (ValueError, AttributeError, KeyError, TypeError):
            bad.append(txt)
            continue
        # The bibliography header is not evidence. The Results/legend body must contain the quote.
        source = norm(text.partition("\n\n")[2])
        for c in cands:
            row = {"id": f"C{len(rows) + 1:03d}", "doi": doi, "paper": txt,
                   **{k: c.get(k) for k in ("g", "pt", "ed", "inv", "sp", "compared_with", "measured", "qt")}}
            if isinstance(c.get("pt"), str) and c["pt"].lower() in EXCLUDED_TYPES:
                row["status"] = "natural_allele"
            elif not candidate_valid(c):
                row["status"] = "invalid_candidate"
            elif not source or norm(c["qt"]) not in source:
                row["status"] = "not_verbatim"
            else:
                row["status"] = "kept"
                keys = gene_keys(c["g"])
                possible, exact = [], []
                for test in by_doi.get(doi.lower(), []):
                    gene = test.get("gene", test.get("g", ""))
                    if light_io.normalise_direction(test.get("expected_direction", test.get("ed"))) != light_io.normalise_direction(c["ed"]):
                        continue
                    if norm(test.get("species", test.get("sp", ""))) != norm(c["sp"]):
                        continue
                    same_gene = norm(gene) == norm(c["g"])
                    if not same_gene and not (keys & gene_keys(gene)):
                        continue
                    identity = test.get("test_id", test.get("id"))
                    possible.append(identity)
                    quote = test.get("quote", test.get("qt", ""))
                    if (same_gene and test.get("perturbation_type", test.get("pt")) == c["pt"]
                            and isinstance(quote, str) and norm(quote) == norm(c["qt"])
                            and bool(test.get("inverse_measure", test.get("inv", False))) == c["inv"]
                            and norm(test.get("compared_with", "")) == norm(c["compared_with"])):
                        exact.append(identity)
                if exact:
                    row["existing"] = exact[0]
                elif possible:
                    row["possible_existing"] = possible
            rows.append(row)

    os.makedirs(cand_dir, exist_ok=True)
    with open(os.path.join(cand_dir, "_table.json"), "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=1)
    kept = [r for r in rows if r["status"] == "kept"]
    for r in kept:
        mark = f" [already {r['existing']}]" if r.get("existing") else ""
        if r.get("possible_existing"):
            mark += " [possible overlap: " + ", ".join(r["possible_existing"]) + "; assess separately]"
        inv = " inv" if r.get("inv") else ""
        print(f"{r['id']} {r['doi']} | {r['g']} | {r['pt']} {r['ed']}{inv} | {r['sp']} | "
              f"vs {r['compared_with']} | {r['measured']}{mark}\n    qt: {r['qt']}")
    dropped = Counter(r["status"] for r in rows if r["status"] != "kept")
    print(f"\npapers read {len(texts) - len(unread) - len(bad)} of {len(texts)}; candidates {len(rows)}; "
          f"kept {len(kept)} ({sum(1 for r in kept if r.get('existing'))} already in the dataset); "
          f"dropped {sum(dropped.values())} ("
          + ", ".join(f"{k} {v}" for k, v in sorted(dropped.items())) + ")")
    for txt in unread:
        print(f"not read yet: {txt}")
    for txt in bad:
        print(f"unreadable candidates file: {txt}")
    return 1 if unread or bad else 0


if __name__ == "__main__":
    sys.exit(main())
