"""
Step 1 *Linking check* — test genes that no curated edge links to the rest of the network.

    python Agent/shared/linking_check.py <NET>

A gene is linked when a usable curated edge leaves it for a node other than the PHENOTYPE node and
that node has a usable path to the PHENOTYPE node (the perturbation reaches the phenotype through
a mechanism; the node's own path may end in its own phenotype edge). A regulator edge into the
gene does not link it, and neither does the gene's own direct phenotype edge (*Test discovery*: it
restates the test). For every gene named in a test's ``g`` — the parts of a combined test, the
gene of a rescue, and explicitly reported tested inputs — this lists the targets that are not linked, with their tests,
why (``no path onward from X`` naming the nodes where every path out of the gene ends, or the gene
itself when it has only regulator edges; ``phenotype edge only`` when its only edge out goes to
the PHENOTYPE node; ``no curated edge``), and whether a query the linking stage logged
(``lit_search.py --tag linking``) named the gene, or for a dead end each node it names
(``searched: yes/no``). Earlier queries (draft, discovery) do not count: they looked for the
gene's phenotype, not for what it acts on; nor does a search ``lit_search.py`` logged as failed.

A usable edge is one the BUILDER can put in ``network.json``: not ``gap: true``, and not an
ungrounded edge (Step 1.6's ``v: "q"``) between two concrete nodes (structure check 6a). Step 1
runs before Step 1.6, so there every confirmed edge is usable; ``builder_tests.py`` applies the
same rule after Step 1.6.

A gene matches a node through the same aliases Step 1.6 uses (species prefix stripped:
``TB1`` matches ``SbTB1``). Exit status 1 when a listed target still needs review, else 0. The archived decision ledger
records completed scientific reviews, including local-only evidence and input aliases.

    python Agent/shared/linking_check.py <NET> --batch K/N

lists only the K-th of N shares of the unlinked genes (every N-th gene, in the listing order),
for N Step 1 workers searching in parallel. The shares depend only on the two Step 1 files, so
they stay the same while the workers' searches mark genes ``searched``. The summary line and the
exit status still cover every gene.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from typing import Dict, Iterable, List, Set, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import light_io                                        # noqa: E402
from provenance import aliases_for                     # noqa: E402

LOG = "lit_search_log.jsonl"
TREATMENT_TYPES = {"treatment", "trt"}
RESCUE_TYPES = {"rescue", "rsc"}
# Both ends of these types -> an ungrounded edge between them is blocked (structure check 6a,
# check_network_structure.CONCRETE_TYPES; the short codes as curated_edges.json writes them).
CONCRETE_TYPES = {"GENE", "G", "PROTEIN_COMPLEX", "PC", "HORMONE", "H", "METABOLITE", "M",
                  "REGULATORY_RNA", "R"}
_GENE_TOKEN = re.compile(r"^(?:[A-Za-z][A-Za-z\-]*\d[A-Za-z0-9;.\-]*|[A-Z][A-Z0-9\-]+|miR\w+)$")


def _keys(name: str) -> Set[str]:
    """Lower-case aliases. A multi-word node keeps only its whole name: the head-noun alias
    Step 1.6 adds for grounding sentences ("Uptake") would match far too much here."""
    if "_" in name or " " in name:
        return {name.lower(), name.replace("_", " ").lower()}
    return {a.lower() for a in aliases_for(name) if " " not in a}


def gene_parts(test: dict) -> List[Tuple[str, Set[str]]]:
    """Recognize gene components, including older space-separated combinations."""
    pt = (test.get("perturbation_type") or test.get("pt") or "").lower()
    if pt in TREATMENT_TYPES:
        return []
    parts = re.split(r"\s*\+\s*", test.get("gene") or test.get("g") or "")
    if pt in RESCUE_TYPES:
        parts = parts[:1]
    out = []
    for part in parts:
        head = re.sub(r"\(.*?\)", " ", part).split()
        # A slash followed by numbers can abbreviate several members of one numbered family.
        expanded = []
        for token in head:
            shorthand = re.fullmatch(r"(.+?)(\d+)((?:/\d+)+)", token)
            if shorthand:
                prefix, first, rest = shorthand.groups()
                expanded.extend(prefix + number for number in [first, *rest.strip("/").split("/")])
            else:
                expanded.append(token)
        for index, name in enumerate(expanded):
            if index and (pt not in {"dko", "tko", "dm", "ep", "cmb", "double_knockout", "triple_knockout", "double_mutant", "epistasis", "combined"}
                          or re.fullmatch(r"[A-Z]\d+[A-Z]", name) or name.lower().endswith("-resistant")):
                continue
            if not _GENE_TOKEN.fullmatch(name) or name.upper() in {"WT", "KO", "OE", "KD", "DKO", "TKO", "LOF", "GOF"}:
                continue
            keys = _keys(name)
            # Parentheses on a single named component can give its alternative locus name.
            if index == 0 and len(expanded) == 1:
                for inner in re.findall(r"\(([^()]*)\)", part):
                    keys |= set().union(*[_keys(tok) for tok in re.split(r"[\s,/]+", inner) if _GENE_TOKEN.fullmatch(tok)] or [set()])
            out.append((name, keys))
    return out


def target_records(tests: List[dict], report: dict, nodes: Dict[str, str]) -> List[dict]:
    """Union of actual test components and the worker's explicitly reported targets.

    A declared novel name gets its own identity until a curated route exists for it.
    An ortholog-like prefix alone does not prove that two explicitly reported loci are identical.
    """
    declared = {}
    for entry in report.get("new_genes", []):
        for tid in entry.get("tests", []):
            declared.setdefault(tid, []).append(entry["name"])
    records = {}
    canonical = {name.casefold(): name for name in nodes}
    for test in tests:
        tid = test.get("test_id", test.get("id"))
        g = test.get("gene", test.get("g", ""))
        pt = (test.get("perturbation_type") or test.get("pt") or "").lower()
        names = {name.casefold(): (name, keys, False) for name, keys in gene_parts(test)}
        for name in declared.get(tid, []):
            names[name.casefold()] = (name, _keys(name), True)
        # Preserve explicitly named treatment/condition components, even when not gene-shaped.
        # A treatment's first component is its intervention; later components are included when
        # a worker or existing network explicitly identified them as mechanistic inputs.
        if pt in TREATMENT_TYPES:
            primary = re.sub(r"\s*\(.*?\)", "", re.split(r"\s*\+\s*", g)[0]).strip()
            if primary:
                names.setdefault(primary.casefold(), (primary, _keys(primary), True))
        for component in re.split(r"\s*\+\s*", g):
            plain = re.sub(r"\s*\(.*?\)", "", component).strip()
            if plain.casefold() in canonical:
                name = canonical[plain.casefold()]
                names.setdefault(name.casefold(), (name, _keys(name), True))
        for name, keys, explicit in names.values():
            key = name.casefold()
            record = records.setdefault(key, {"name": canonical.get(key, name), "tests": [], "species": set(), "keys": set(), "explicit": False})
            if tid not in record["tests"]:
                record["tests"].append(tid)
            if test.get("species", test.get("sp")):
                record["species"].add(test.get("species", test.get("sp")))
            record["keys"].update(keys)
            record["explicit"] |= explicit
    return list(records.values())


def _types(cur: dict) -> Dict[str, str]:
    nodes = cur.get("nodes") or {}
    if isinstance(nodes, dict):
        return {n: str(t).upper() for n, t in nodes.items()}
    return {n.get("id", n.get("name")): str(n.get("type", n.get("ty", ""))).upper() for n in nodes}


def blocked(e: dict, types: Dict[str, str]) -> bool:
    """An ungrounded edge between two concrete nodes: structure check 6a keeps it out."""
    return e.get("v", e.get("verification")) == "q" and \
        types.get(e.get("source", e.get("s"))) in CONCRETE_TYPES and \
        types.get(e.get("target", e.get("t"))) in CONCRETE_TYPES


def usable_graph(cur: dict) -> Dict[str, Set[str]]:
    """source -> targets over the usable curated edges (see the module docstring)."""
    types = _types(cur)
    out: Dict[str, Set[str]] = {}
    for e in cur.get("edges", []):
        s, t = e.get("source", e.get("s")), e.get("target", e.get("t"))
        if s == t or e.get("gap"):
            continue
        if blocked(e, types):
            continue
        out.setdefault(s, set()).add(t)
    return out


def reaching(g: Dict[str, Set[str]], phenotype: str) -> Set[str]:
    """The nodes with a usable path to ``phenotype`` (``phenotype`` included)."""
    rev: Dict[str, Set[str]] = {}
    for s, ts in g.items():
        for t in ts:
            rev.setdefault(t, set()).add(s)
    seen, todo = {phenotype}, [phenotype]
    while todo:
        for s in rev.get(todo.pop(), ()):
            if s not in seen:
                seen.add(s)
                todo.append(s)
    return seen


def dead_ends(g: Dict[str, Set[str]], starts: Iterable[str]) -> List[str]:
    """Where every usable path from ``starts`` stops: the nodes they reach with no usable edge
    out (a start itself when it has none). Only for starts that do not reach the phenotype."""
    seen, todo = set(starts), list(starts)
    while todo:
        for t in g.get(todo.pop(), ()):
            if t not in seen:
                seen.add(t)
                todo.append(t)
    return sorted(n for n in seen if not g.get(n)) or sorted(starts)


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    ap.add_argument("--batch", default="1/1", help="K/N: list only the K-th of N shares of the targets")
    ap.add_argument("--json", action="store_true", help="emit all target statuses and the selected unlinked share as JSON")
    ap.add_argument("--include-network-nodes", action="store_true", help="also review named graph nodes without experimental records")
    ap.add_argument("--bridge-queue", action="store_true", help="group reviewed unlinked targets sharing a missing downstream bridge")
    args = ap.parse_args(argv)
    try:
        share, shares = (int(x) for x in args.batch.split("/"))
        assert 1 <= share <= shares
    except (ValueError, AssertionError):
        ap.error("--batch must be K/N with 1 <= K <= N")
    data = os.path.join(args.net, "data")
    cur = light_io.load(os.path.join(data, "curated_edges.json"))
    tests = light_io.load(os.path.join(data, "perturbation_dataset.json")).get("perturbations", [])
    phenotype = cur.get("metadata", {}).get("phenotype_node", "")
    nodes = cur.get("nodes") or {}
    names = list(nodes) if isinstance(nodes, dict) else [n.get("id", n.get("name")) for n in nodes]
    any_edge, non_phenotype = set(), set()
    for e in cur.get("edges", []):
        s, t = e.get("source", e.get("s")), e.get("target", e.get("t"))
        any_edge |= {s, t}
        if phenotype not in (s, t):
            non_phenotype |= {s, t}
    graph = usable_graph(cur)
    reach = reaching(graph, phenotype)
    onward = {n: sorted(t for t in ts if t != phenotype) for n, ts in graph.items()}
    linked = {n for n, ts in onward.items() if any(t in reach for t in ts)}
    to_phenotype = {n for n, ts in graph.items() if phenotype in ts}
    key_to_node: Dict[str, str] = {}
    for n in names:
        for k in _keys(n):
            key_to_node.setdefault(k, n)

    queries = []
    log = os.path.join(data, LOG)
    if os.path.isfile(log):
        for line in open(log, encoding="utf-8"):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("tag") == "linking" and not entry.get("failed"):
                queries.append(entry.get("query", "").lower())

    report_path = os.path.join(data, "step1_report.json")
    report = light_io.load(report_path) if os.path.isfile(report_path) else {}
    records = target_records(tests, report, _types(cur))
    if args.include_network_nodes:
        recorded = {entry["name"].casefold() for entry in records}
        for name in sorted(any_edge - {phenotype}):
            if name.casefold() not in recorded:
                records.append({"name": name, "tests": [], "species": set(),
                                "keys": _keys(name), "explicit": True})
    all_targets = []
    for entry in records:
        name, keys = entry["name"], entry["keys"]
        exact = {n for n in names if n.casefold() == name.casefold()}
        # The recorded name is stronger evidence than a generated cross-species alias.
        node_hits = exact or (set() if entry["explicit"] else {key_to_node[k] for k in keys if k in key_to_node})
        if entry["explicit"] and not exact:
            keys = {name.casefold(), name.replace("_", " ").casefold()}
        is_linked = bool(node_hits & linked)
        starts = sorted({t for n in node_hits for t in onward.get(n, ())})
        ends = []
        if is_linked:
            why = "mechanistic route to phenotype"
        elif starts or (node_hits & non_phenotype and not node_hits & to_phenotype):
            ends = dead_ends(graph, starts) if starts else sorted(node_hits & non_phenotype)
            why = f"no path onward from {', '.join(ends)}"
            keys = set().union(*[_keys(n) for n in ends])
        else:
            why = "phenotype edge only" if node_hits & any_edge else "no curated edge"
        searched = any(re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", q)
                       for key in keys for q in queries)
        all_targets.append({"name": name, "tests": entry["tests"], "species": sorted(entry["species"]),
                            "why": why, "linked": is_linked, "searched": searched,
                            "matchedNodes": sorted(node_hits), "deadEnds": ends})
    decisions = {}
    merged = os.path.join(data, "step1_parts", "merged")
    if os.path.isdir(merged):
        for filename in sorted(os.listdir(merged)):
            if not filename.startswith("linking_") or not filename.endswith(".json"):
                continue
            try:
                with open(os.path.join(merged, filename), encoding="utf-8") as stream:
                    for decision in json.load(stream).get("linking_decisions", []):
                        if (decision.get("name") and decision.get("outcome") in {"proposed", "unresolved"}
                                and str(decision.get("reason", "")).strip()):
                            decisions[decision["name"].casefold()] = decision
            except (OSError, ValueError):
                continue
    for entry in all_targets:
        decision = decisions.get(entry["name"].casefold())
        entry["reviewed"] = decision is not None
        if decision:
            entry["decision"] = decision
    unlinked = sorted((entry for entry in all_targets if not entry["linked"]),
                      key=lambda entry: ((entry["tests"][0] if entry["tests"] else "") or "", entry["name"].casefold()))
    not_searched = sum(not entry["searched"] for entry in unlinked)
    # Older runs used successful tagged queries as their completion record. New runs
    # have an explicit evidence decision, including local-only findings and input aliases.
    pending = sum(not entry["reviewed"] and (bool(decisions) or not entry["searched"]) for entry in unlinked)
    selected = [entry for i, entry in enumerate(unlinked) if i % shares == share - 1]
    if args.bridge_queue:
        groups: Dict[str, dict] = {}
        for entry in unlinked:
            decision = entry.get("decision", {})
            if decision.get("outcome") != "unresolved":
                continue
            bridge = decision.get("bridge") or {}
            candidates = set(entry["deadEnds"])
            if isinstance(bridge, dict) and str(bridge.get("node", "")).strip():
                candidates.add(bridge["node"].strip())
            for name in sorted(candidates):
                key = name.casefold().replace("_", " ")
                group = groups.setdefault(key, {"names": [name], "targets": []})
                group["targets"].append(entry)
        # Retain shared bridges and coalesce overlapping groups so no target is dispatched twice.
        combined = []
        for group in groups.values():
            if len(group["targets"]) < 2:
                continue
            names = set(group["names"])
            targets = {entry["name"].casefold(): entry for entry in group["targets"]}
            for previous in combined[:]:
                if targets.keys() & previous["targets"].keys():
                    names.update(previous["names"])
                    targets.update(previous["targets"])
                    combined.remove(previous)
            combined.append({"names": names, "targets": targets})
        result = [{"bridges": sorted(group["names"]), "targets": list(group["targets"].values())} for group in combined]
        print(json.dumps({"groups": result, "targets": sum(len(group["targets"]) for group in result)}, indent=2))
        return 0
    if args.json:
        print(json.dumps({"targets": all_targets, "unlinked": selected, "totalUnlinked": len(unlinked), "pending": pending, "notSearched": not_searched}))
    else:
        for entry in selected:
            review = " — reviewed: yes" if entry["reviewed"] else ""
            print(f"{entry['name']} ({', '.join(entry['tests'])}): {entry['why']} — searched: {'yes' if entry['searched'] else 'no'}{review}")
        print(f"\ntest genes not linked to the network: {len(unlinked)}; not yet searched: {not_searched}; pending review: {pending}")
    return 1 if pending else 0


if __name__ == "__main__":
    sys.exit(main())
