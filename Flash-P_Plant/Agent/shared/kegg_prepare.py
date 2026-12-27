"""
Step 1.6, KEGG grounding part 1 — prepare the KEGG resolver's batches (spec 2026-11-19 §2-3).

    python Agent/shared/kegg_prepare.py <NET> [--out-dir DIR]

Chooses the KEGG genome (``kegg.choose_genome``: the species' own, else same genus, else same
family), then lists KEGG candidates (``kegg.candidates``) for every node the KEGG step must
resolve. Which nodes: ``kegg_ground.in_scope``, the same rule ``kegg_ground.py`` checks rows
with — sources and metabolite targets of ungrounded gene/metabolite -> metabolite/hormone edges,
and the trait node when its wording passes the measure-word gate (resolved as a compound, its
wording given as the full name). Hormone nodes are never listed (the hormone table).

A node goes into a batch for the ``flashp-kegg-resolver`` agent (Haiku) when it has at least one
candidate and no cached pick (``kegg.picks``, keyed by genome, node, full name, node type and
resolver version):
``data/kegg_batches/batch_NN.json``, at most 25 nodes each,
``{network, batch, genome, genome_species, species, items: [{id, node, node_type, full_name,
species, candidates}]}``. ``id`` is a short id (``N01`` ...) the agent's records answer with.
``prepared.json`` holds the genome choice and, for every node in scope, its pick key, type,
full name, candidates, id and batch (null when not batched) and whether the pick is cached (a
cached pick counts only when it was made from the same candidate ids: ``picks.same_candidates``).

Old ``batch_*`` / ``retry_*`` files and ``prepared.json`` are cleared first. Prints
``batches: <paths>`` or ``batches: none``, then ``exit code: N``. KEGG or NCBI unreachable:
prints ``KEGG unavailable: ...`` and writes nothing (exit 0). No genome, own or relative: no
batches (exit 0). Exit 2 when the network's files cannot be read.

Then dispatch one ``flashp-kegg-resolver`` per batch, then ``kegg_ground.py``.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict
from typing import Callable, Dict, List, Optional

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cli_exit                                        # noqa: E402
import kegg_ground as kg                               # noqa: E402
from kegg import KeggClient, KeggUnavailable, build_species_graph, choose_genome   # noqa: E402
from kegg.candidates import compound_candidates, gene_candidates, trait_candidates  # noqa: E402
from kegg.picks import load_picks, pick_key, same_candidates   # noqa: E402

BATCH_DIR = os.path.join("data", "kegg_batches")
BATCH_SIZE = 25


def _clear(out_dir: str) -> None:
    if not os.path.isdir(out_dir):
        return
    for name in os.listdir(out_dir):
        if (name == "prepared.json" or name.startswith(("batch_", "retry_"))) \
                and name.endswith(".json"):
            os.remove(os.path.join(out_dir, name))


def _write_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def _candidates(scope: "kg.Scope", files: "kg.NetworkFiles", org: str,
                client: KeggClient, progress: Optional[Callable] = None) -> Dict[str, list]:
    """{node: [Candidate]} for every node in scope. Raises KeggUnavailable."""
    species_compounds = frozenset()
    if any(t != kg.NODE_GENE for t in scope.nodes.values()):
        graph = build_species_graph(org, client,
                                    lambda done, total, current: progress("pathways", done, total, current)
                                    if progress else None)
        species_compounds = frozenset(c for r in graph.reactions.values()
                                      for c in r.substrates | r.products)
    out = {}
    for index, (node, node_type) in enumerate(sorted(scope.nodes.items())):
        if progress:
            progress("candidates", index, len(scope.nodes), node)
        full_name = files.full_names.get(node, "")
        if node_type == kg.NODE_GENE:
            out[node] = gene_candidates(node, full_name, org, client, species=files.species)
        elif node_type == kg.NODE_TRAIT:
            out[node] = trait_candidates(scope.wordings, client, species_compounds)
        else:
            out[node] = compound_candidates(node, full_name, client, species_compounds)
    if progress:
        progress("candidates", len(scope.nodes), len(scope.nodes), "")
    return out


def prepare_network(net: str, out_dir: Optional[str] = None,
                    client: Optional[KeggClient] = None,
                    lineage: Optional[Callable[[str], List[str]]] = None,
                    progress_path: Optional[str] = None) -> int:
    """Write the batches and prepared.json; print what was done. Returns the exit code."""
    out_dir = out_dir or os.path.join(net, BATCH_DIR)
    try:
        files = kg.read_network(net)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"cannot read the network's curated_edges.json / evidence.json ({exc})",
              file=sys.stderr)
        return 2
    def progress(phase, done=0, total=0, current=""):
        if not progress_path:
            return
        path = progress_path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        _write_json(tmp, {"phase": phase, "processed": done, "total": total, "current": current})
        os.replace(tmp, path)

    scope = kg.in_scope(files.rows, files.types, files.trait, files.triples)
    out_name = os.path.basename(os.path.abspath(net.rstrip("/\\")))
    if not scope.nodes:   # nothing to resolve: no KEGG or NCBI request
        _clear(out_dir)
        os.makedirs(out_dir, exist_ok=True)
        _write_json(os.path.join(out_dir, "prepared.json"),
                    {"network": out_name, "species": files.species, "genome": None, "nodes": {}})
        progress("ready")
        print("no ungrounded edge in scope: nothing to resolve")
        print("batches: none")
        return 0
    client = client or KeggClient()
    candidates: Dict[str, list] = {}
    try:
        progress("genome")
        genome = choose_genome(files.species, client, lineage)
        if genome.code:
            candidates = _candidates(scope, files, genome.code, client, progress)
    except KeggUnavailable as exc:
        progress("unavailable", current=str(exc))
        print(f"KEGG unavailable: {exc}; nothing written")
        print("batches: none")
        return 0

    picks = load_picks(client.cache_dir)
    nodes: Dict[str, dict] = {}
    items: List[dict] = []
    for node, node_type in sorted(scope.nodes.items()) if genome.code else ():
        full_name = (scope.trait_full_name if node_type == kg.NODE_TRAIT
                     else files.full_names.get(node, ""))
        key = pick_key(genome.code, node, full_name, node_type)
        cands = [asdict(c) for c in candidates.get(node, [])]
        for c in cands:
            c["sources"] = list(c["sources"])
        cached = key in picks and same_candidates(picks[key], cands)   # else asked again
        entry = {"key": key, "node_type": node_type, "full_name": full_name,
                 "candidates": cands, "cached": cached, "id": None, "batch": None}
        if cands and not cached:
            entry["id"] = f"N{len(items) + 1:02d}"
            items.append({"id": entry["id"], "node": node, "node_type": node_type,
                          "full_name": full_name, "species": files.species,
                          "candidates": cands})
        nodes[node] = entry

    _clear(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    name = out_name
    paths = []
    size = max(1, BATCH_SIZE)
    for b, start in enumerate(range(0, len(items), size), 1):
        tag = f"batch_{b:02d}"
        chunk = items[start:start + size]
        path = os.path.join(out_dir, tag + ".json")
        _write_json(path, {"network": name, "batch": tag, "genome": genome.code,
                           "genome_species": genome.relative or files.species,
                           "species": files.species, "items": chunk})
        for it in chunk:
            nodes[it["node"]]["batch"] = tag
        paths.append(path)
    _write_json(os.path.join(out_dir, "prepared.json"),
                {"network": name, "species": files.species, "genome": asdict(genome),
                 "nodes": nodes})

    if not genome.code:
        print(f"no KEGG genome (own or relative) for {files.species or 'an unnamed species'}: "
              f"nothing to resolve")
    else:
        borrowed = f", {genome.level}: {genome.relative}" if genome.level != "own" else ""
        cached = sum(e["cached"] for e in nodes.values())
        empty = sum(not e["candidates"] for e in nodes.values())
        print(f"KEGG genome {genome.code}{borrowed}; {len(nodes)} node(s) in scope: "
              f"{len(items)} for the resolver in {len(paths)} batch(es), {cached} with a "
              f"cached pick, {empty} without candidates")
    progress("ready", len(nodes), len(nodes))
    print("batches: " + (" ".join(paths) if paths else "none"))
    return 0


def main(argv: Optional[List[str]] = None, client: Optional[KeggClient] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Prepare the KEGG resolver's candidate batches (Step 1.6, KEGG grounding).")
    ap.add_argument("network")
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args(argv)
    return prepare_network(args.network, args.out_dir, client or KeggClient(),
                           progress_path=os.path.join(args.network, "data", "kegg_progress.json"))


def cli(argv: Optional[List[str]] = None) -> None:
    """``main`` with ``exit code: N`` as the last output line (read through ``| tail``)."""
    cli_exit.run(lambda: main(argv))


if __name__ == "__main__":
    cli()
