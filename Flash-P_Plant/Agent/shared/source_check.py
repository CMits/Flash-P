"""
Step 1 *Upstream check* — the genes and hormones in ``curated_edges.json`` that regulate something
but have no curated regulator, and that a test names or that have two or more targets.

    python Agent/shared/source_check.py <NET>

A node with no regulator becomes a source node in the network: nothing upstream can reach it, and
an untested source counts against the source-node share (``PIPELINE_REFERENCE.md`` →
*Source-node share*). This lists each such node of a gene or hormone type (never an ENVIRONMENT,
PROCESS, METABOLITE or PHENOTYPE node) that a test names (``gene_parts``, as in
``linking_check.py``) or that has at least ``MIN_TARGETS`` curated targets, with its targets, why
it is listed (``tested``, ``N targets``). Only usable, evidence-backed relationships count; an unconfirmed gap cannot hide a source. Earlier
searches that named a node may have looked for its targets. Review the upstream role of each
listed node using saved evidence first, with targeted searches when necessary.

    python Agent/shared/source_check.py <NET> --batch K/N

lists only the K-th of N shares (every N-th node, in name order), for N workers searching in
parallel; the shares depend only on the two Step 1 files, which the workers do not edit. The
summary line covers every node. Always exits 0: the check runs one round, and a node still without
a regulator after its search is left as a source.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Dict, List, Set

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import light_io                                        # noqa: E402
from linking_check import _keys, target_records, usable_graph             # noqa: E402

AUDITED_TYPES = {"GENE", "G", "PROTEIN_COMPLEX", "PC", "REGULATORY_RNA", "R", "HORMONE", "H"}
MIN_TARGETS = 2


def sources_to_audit(cur: dict, tests: List[dict], report: dict | None = None) -> Dict[str, dict]:
    """List eligible unregulated sources, including explicit tested loci and inputs."""
    nodes = cur.get("nodes") or {}
    types = nodes if isinstance(nodes, dict) else {n.get("id", n.get("name")): n.get("type", n.get("ty"))
                                                   for n in nodes}
    targets = usable_graph(cur)
    regulated = {target for downstream in targets.values() for target in downstream}
    aliases: Dict[str, Set[str]] = {}
    exact = {name.casefold(): name for name in types}
    for name in types:
        for key in _keys(name):
            aliases.setdefault(key, set()).add(name)
    tested: Dict[str, dict] = {}
    for target in target_records(tests, report or {}, types):
        match = exact.get(target["name"].casefold())
        candidates = {match} if match else set().union(*(aliases.get(key, set()) for key in target["keys"]))
        # A distinct declared locus cannot be assigned to a different ortholog by name alone.
        if not match and (target["explicit"] or len(candidates) != 1):
            continue
        for name in candidates:
            entry = tested.setdefault(name, {"tests": set(), "species": set()})
            entry["tests"].update(target["tests"])
            entry["species"].update(target["species"])

    out = {}
    for name in sorted(targets):
        if name in regulated or str(types.get(name, "")).upper() not in AUDITED_TYPES:
            continue
        if name in tested:
            why = "tested"
        elif len(targets[name]) >= MIN_TARGETS:
            why = f"{len(targets[name])} targets"
        else:
            continue
        context = tested.get(name, {})
        out[name] = {"targets": sorted(targets[name]), "why": why, "type": types[name],
                     "tests": sorted(context.get("tests", [])), "species": sorted(context.get("species", []))}
    return out


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    ap.add_argument("--batch", default="1/1", help="K/N: list only the K-th of N shares of the nodes")
    ap.add_argument("--json", action="store_true", help="emit the full source queue and selected share as JSON")
    args = ap.parse_args(argv)
    try:
        share, shares = (int(x) for x in args.batch.split("/"))
        assert 1 <= share <= shares
    except (ValueError, AssertionError):
        ap.error("--batch must be K/N with 1 <= K <= N")
    data = os.path.join(args.net, "data")
    cur = light_io.load(os.path.join(data, "curated_edges.json"))
    tests = light_io.load(os.path.join(data, "perturbation_dataset.json")).get("perturbations", [])
    report_path = os.path.join(data, "step1_report.json")
    report = light_io.load(report_path) if os.path.isfile(report_path) else {}
    listed = sources_to_audit(cur, tests, report)
    sources = [{"name": name, **entry} for name, entry in listed.items()]
    selected = [entry for i, entry in enumerate(sources) if i % shares == share - 1]
    if args.json:
        print(json.dumps({"sources": sources, "selected": selected, "total": len(sources),
                          "regulated": sorted({target for downstream in usable_graph(cur).values() for target in downstream})}))
    else:
        for entry in selected:
            print(f"{entry['name']} ({entry['why']}; targets {', '.join(entry['targets'])})")
        print(f"\nsource nodes to search for regulators: {len(listed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
