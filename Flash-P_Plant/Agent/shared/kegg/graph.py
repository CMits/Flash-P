"""The trait species' KEGG reaction graph, parsed from its metabolic KGML maps.

Maps: the organism's ``list/pathway/<org>`` entries numbered below 01100 (metabolism;
the global/overview maps 011xx-012xx and all non-metabolic maps are excluded).

From each map's KGML: every ``<reaction>`` element (substrates, products, reversible or
not; a ``name`` may hold several ``rn:`` ids), and every ``type="gene"`` entry, whose
space-separated gene ids become genes of the reactions in its ``reaction`` attribute.
``type="ortholog"`` entries (a KO with no gene of this species) never count. The same
reaction drawn in several maps is merged; only reactions with >= 1 species gene are kept.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

from .client import KeggClient, KeggUnavailable

METABOLISM_END = 1100   # map numbers below this are metabolic pathway maps


@dataclass(frozen=True)
class Reaction:
    rid: str
    substrates: frozenset[str]
    products: frozenset[str]
    reversible: bool
    genes: frozenset[str]
    maps: frozenset[str]


@dataclass
class SpeciesGraph:
    org: str
    reactions: Dict[str, Reaction] = field(default_factory=dict)
    by_gene: Dict[str, Set[str]] = field(default_factory=dict)   # gene id -> reaction ids


def _ids(attr: str, prefix: str) -> List[str]:
    """``"rn:R1 rn:R2"`` -> ``["R1", "R2"]`` (only tokens carrying ``prefix``)."""
    return [tok[len(prefix):] for tok in (attr or "").split() if tok.startswith(prefix)]


def metabolic_maps(org: str, client: KeggClient) -> List[str]:
    """The organism's metabolic map ids (``ath00941`` ...) from ``list/pathway/<org>``."""
    maps = []
    for line in client.get(f"list/pathway/{org}").splitlines():
        map_id = line.split("\t", 1)[0].strip()
        if map_id.startswith("path:"):
            map_id = map_id[len("path:"):]
        number = map_id[len(org):]
        if map_id.startswith(org) and number.isdigit() and int(number) < METABOLISM_END:
            maps.append(map_id)
    return maps


def parse_kgml(text: str, org: str) -> Tuple[List[Reaction], Dict[str, Set[str]]]:
    """One KGML map: its reactions (with the species genes drawn on them in this map) and
    every reaction id -> species genes, including ids with no ``<reaction>`` element here."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise KeggUnavailable(f"malformed KGML: {exc}") from exc
    map_id = (root.get("name") or "").replace("path:", "")

    genes_of: Dict[str, Set[str]] = {}
    for entry in root.iter("entry"):
        if entry.get("type") != "gene":
            continue
        genes = {g for g in (entry.get("name") or "").split() if g.startswith(f"{org}:")}
        for rid in _ids(entry.get("reaction"), "rn:"):
            genes_of.setdefault(rid, set()).update(genes)

    reactions = []
    for element in root.iter("reaction"):
        substrates = frozenset(_ids(" ".join(s.get("name", "") for s in element.iter("substrate")), "cpd:"))
        products = frozenset(_ids(" ".join(p.get("name", "") for p in element.iter("product")), "cpd:"))
        for rid in _ids(element.get("name"), "rn:"):
            reactions.append(Reaction(
                rid=rid, substrates=substrates, products=products,
                reversible=element.get("type") == "reversible",
                genes=frozenset(genes_of.get(rid, ())),
                maps=frozenset({map_id}) if map_id else frozenset()))
    return reactions, genes_of


def _merge(a: Reaction, b: Reaction) -> Reaction:
    """Union ``b`` into ``a``, keeping ``a``'s (first-seen) orientation.

    A map that draws the reaction the other way round is swapped before the union, so no
    compound sits on both sides, and the reaction is then reversible: two maps drawing
    opposite directions is evidence that it runs both ways.
    """
    substrates, products = b.substrates, b.products
    flipped = bool(substrates & a.products or products & a.substrates)
    if flipped:
        substrates, products = products, substrates
    return Reaction(rid=a.rid, substrates=a.substrates | substrates,
                    products=a.products | products,
                    reversible=a.reversible or b.reversible or flipped,
                    genes=a.genes | b.genes, maps=a.maps | b.maps)


def build_species_graph(org: str, client: KeggClient,
                        progress: Optional[Callable[[int, int, str], None]] = None) -> SpeciesGraph:
    """All gene-backed reactions of ``org``'s metabolic maps.

    Any failed map download raises ``KeggUnavailable``: a partial graph would silently
    under-ground edges, so none is returned.
    """
    merged: Dict[str, Reaction] = {}
    # A gene may be drawn for a reaction in a map that lacks that reaction's element;
    # its genes still belong to the reaction defined in another map.
    all_genes: Dict[str, Set[str]] = {}
    maps = metabolic_maps(org, client)
    for index, map_id in enumerate(maps):
        if progress:
            progress(index, len(maps), map_id)
        reactions, genes_of = parse_kgml(client.get(f"get/{map_id}/kgml"), org)
        for rid, genes in genes_of.items():
            all_genes.setdefault(rid, set()).update(genes)
        for reaction in reactions:
            prior = merged.get(reaction.rid)
            merged[reaction.rid] = _merge(prior, reaction) if prior else reaction

    if progress:
        progress(len(maps), len(maps), "")
    graph = SpeciesGraph(org=org)
    for rid, reaction in merged.items():
        genes = reaction.genes | frozenset(all_genes.get(rid, ()))
        if not genes:
            continue
        if genes != reaction.genes:
            reaction = Reaction(rid, reaction.substrates, reaction.products,
                                reaction.reversible, genes, reaction.maps)
        graph.reactions[rid] = reaction
        for gene in reaction.genes:
            graph.by_gene.setdefault(gene, set()).add(rid)
    return graph
