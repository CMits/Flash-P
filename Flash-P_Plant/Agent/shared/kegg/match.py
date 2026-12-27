"""Does a curated edge follow the trait species' KEGG reactions? (``match_edge``)

Edge kinds (spec section 4), each allowed to span at most ``max_steps`` (3) reactions:

  ``enzyme_product``     Gene -> Metabolite/Hormone, sign +: a reaction of the gene makes the
                         target, or makes a compound the target lies <= 2 further reactions
                         downstream of.
  ``enzyme_substrate``   Gene -| Metabolite/Hormone, sign -: a reaction of the gene consumes
                         the target, or consumes a compound <= 2 reactions downstream of the
                         target (the target is upstream of the enzyme: PAO -| chlorophyll).
  ``substrate_product``  Metabolite -> Metabolite/Hormone, sign +: the target lies <= 3
                         reactions downstream of the source. A hormone source is out of scope.

The walk crosses a reaction from substrate to product. A reversible reaction (KEGG type
``reversible``, or a merged reaction with a compound on both sides) may also be crossed
product -> substrate; any path doing so is flagged ``reversible``. Cofactors and currency
metabolites (``COFACTORS``) are never a path node, a start or the matched compound. Group
carriers (``CARRIERS``: thiamin diphosphate, folates, lipoyl, ACP, glutathione, FAD,
quinones, and the amino donors glutamate and glutamine) may be an edge's end -- the
matched target, or the named source -- but are never
an intermediate: the walk never continues through one, so they cannot bridge pathways.
When a carrier with a currency form (``CARRIER_PAIRS``: glutamate/2-oxoglutarate,
glutamine/glutamate, glutathione/its disulfide) is an edge's end, no walk for that edge crosses
a group transfer: the carrier and its form on opposite sides, and a third compound (not a
cofactor or carrier) on each side. A transaminase is not a glutamate source; GOGAT, GS and
glutathione reductase, which make the carrier from its form alone, are. ``carrier_endpoint`` marks a result with any carrier end.

Shortest path wins; ties go to fewer backward crossings, then the smaller reaction-id
sequence. A gene source may hold several genes (paralogues): the edge matches if any does,
and ``genes`` lists every gene that matches within the step limit.

Direction, metabolite edges. A fully forward source -> target path (the shortest such) is
direct support: the edge matches, flagged ``also_opposite`` when a fully forward
target -> source path of any length within the step limit also exists (a synthesis /
degradation cycle: feruloyl-CoA -(CCR)-> coniferaldehyde -> ferulate -> feruloyl-CoA;
dihydroquercetin <-> leucocyanidin by DFR one way, LDOX side activity the other). Otherwise
the shortest path (needing a backward crossing) is ``SIGN_CONTRADICTS`` when a fully forward
return no longer than it exists, and matches (flagged when a longer forward return exists)
when not. A target lying only upstream is ``NO_MATCH``.

Direction, gene edges. Both the edge's own-sign rule and the opposite-sign rule are walked;
each keeps its shortest path (fewest backward crossings first). ``SIGN_CONTRADICTS`` when
  - only the opposite rule matches; or
  - the opposite path is strictly shorter (gene -| its own direct product contradicts even
    when a longer loop back round to its substrate also fits); or
  - the two are equally long and the own path needs a backward crossing (whether or
    not the opposite path does: the conservative reading).
At equal length with the own path forwards, the edge matches; ``also_opposite`` is True
only when the opposite path is forwards too (an enzyme with several reactions that both
makes and uses the compound), so it can be counted separately. A longer opposite path (a loop
through other enzymes, e.g. DFR -> leucocyanidin -> (ANS) -> dihydroquercetin) is ignored.

Failure reasons: ``OUT_OF_SCOPE`` (type pair not one of the three kinds),
``SIGN_CONTRADICTS`` (above; gene + matching only as a substrate, gene - matching only as a
product; any metabolite -| metabolite), ``NO_MATCH``. An unresolved name hit passes its own
reason (``gene not resolved`` / ``compound not resolved``) through.

The reaction adjacency is cached per ``SpeciesGraph`` object on first use: a graph must not
be modified after it has been passed to ``match_edge`` (``build_species_graph`` output never
is).
"""

from __future__ import annotations

import weakref
from dataclasses import dataclass, replace
from typing import Callable, Dict, FrozenSet, Iterable, List, Optional, Tuple, Union

from .graph import SpeciesGraph
from .names import CARRIER_PAIRS, CARRIERS, COFACTORS, CompoundHit, GeneHit

Hit = Union[GeneHit, CompoundHit]

OUT_OF_SCOPE = "out of scope"
NO_MATCH = "no matching reaction"
SIGN_CONTRADICTS = "sign contradicts reaction"

ENZYME_PRODUCT = "enzyme_product"
ENZYME_SUBSTRATE = "enzyme_substrate"
SUBSTRATE_PRODUCT = "substrate_product"

GENE = "G"
METABOLITE = "M"
COMPOUND_TYPES = frozenset({"M", "H"})


@dataclass(frozen=True)
class MatchResult:
    ok: bool
    kind: str
    steps: int
    reactions: Tuple[str, ...]
    intermediates: Tuple[str, ...]
    genes: Tuple[str, ...]
    reversible: bool
    reason: str
    also_opposite: bool = False   # own and opposite readings both forwards, same steps
    carrier_endpoint: bool = False   # the source or target is a carrier (CARRIERS)


def _fail(kind: str, reason: str) -> MatchResult:
    return MatchResult(ok=False, kind=kind, steps=0, reactions=(), intermediates=(), genes=(),
                       reversible=False, reason=reason)


# ------------------------------------------------------------------ walk

@dataclass(frozen=True)
class _Path:
    """A walk between compounds: the reactions crossed and the compounds entered after each."""
    reactions: Tuple[str, ...] = ()
    nodes: Tuple[str, ...] = ()
    backward: int = 0   # reactions crossed product -> substrate

    @property
    def key(self) -> tuple:
        return (len(self.reactions), self.backward, self.reactions)

    def then(self, rid: str, node: str, backward: bool) -> "_Path":
        return _Path(self.reactions + (rid,), self.nodes + (node,), self.backward + backward)


Step = Tuple[str, str, bool]   # (reaction id, next compound, crossed backward?)


def _runs_backward(reaction) -> bool:
    return reaction.reversible or bool(reaction.substrates & reaction.products)


def _crossings(reaction) -> Iterable[Tuple[str, str, bool]]:
    """(from, to, backward) for every compound pair a reaction connects, cofactors left out."""
    left = reaction.substrates - COFACTORS
    right = reaction.products - COFACTORS
    for a in left:
        for b in right:
            if a != b:
                yield a, b, False
    if _runs_backward(reaction):
        for a in right:
            for b in left:
                if a != b:
                    yield a, b, True


def _is_end_only(compound: str, path: _Path) -> bool:
    """A carrier reached by a reaction may end a walk but never be walked through."""
    return compound in CARRIERS and bool(path.reactions)


# One adjacency per graph object (SpeciesGraph is a mutable dataclass, so unhashable): keyed by
# id(), dropped when the graph is garbage-collected. See the module docstring: the graph must
# not change after its first match.
_adjacency_cache: Dict[int, Dict[str, List[Step]]] = {}


def _adjacency(graph: SpeciesGraph) -> Dict[str, List[Step]]:
    """compound -> [(reaction, next compound, backward?)], built once per graph object."""
    key = id(graph)
    cached = _adjacency_cache.get(key)
    if cached is None:
        cached = {}
        for rid, reaction in graph.reactions.items():
            for a, b, backward in _crossings(reaction):
                cached.setdefault(a, []).append((rid, b, backward))
        _adjacency_cache[key] = cached
        weakref.finalize(graph, _adjacency_cache.pop, key, None)
    return cached


def _walk(starts: Dict[str, _Path], graph: SpeciesGraph, depth: int,
          banned: FrozenSet[str] = frozenset(), forward_only: bool = False
          ) -> Dict[str, _Path]:
    """Best path to every compound reachable from ``starts`` in <= ``depth`` more reactions.

    Breadth-first, layer by layer; a compound keeps the path it was first reached by, and
    within a layer the smallest (backward crossings, reaction ids). The path key only grows
    by appending, so the best path to a compound extends a best path to its predecessor.
    Carriers reached by a reaction are recorded but not expanded; ``banned`` reactions are
    never crossed; ``forward_only`` never crosses a reaction product -> substrate.
    """
    adjacency = _adjacency(graph)
    best: Dict[str, _Path] = dict(starts)
    frontier = {n: p for n, p in starts.items() if not _is_end_only(n, p)}
    for _ in range(depth):
        layer: Dict[str, _Path] = {}
        for node, path in frontier.items():
            for rid, nxt, backward in adjacency.get(node, ()):
                if nxt in best or rid in banned or (forward_only and backward):
                    continue
                candidate = path.then(rid, nxt, backward)
                if nxt not in layer or candidate.key < layer[nxt].key:
                    layer[nxt] = candidate
        if not layer:
            break
        best.update(layer)
        frontier = {n: p for n, p in layer.items() if not _is_end_only(n, p)}
    return best


def _best(paths: Iterable[_Path]) -> Optional[_Path]:
    return min(paths, key=lambda p: p.key, default=None)


# ------------------------------------------------------------------ edge kinds

Rule = Callable[[FrozenSet[str], FrozenSet[str], SpeciesGraph, int, FrozenSet[str]],
                Tuple[Optional[_Path], Tuple[str, ...]]]


def _carrier_role_reactions(ends: FrozenSet[str], graph: SpeciesGraph) -> FrozenSet[str]:
    """Group transfers of an end carrier: reactions with the carrier and its currency form on
    opposite sides AND a third compound (not a cofactor or carrier) on each side, e.g.
    oxo-acid + Glu -> amino acid + 2-oxoglutarate. Making the carrier from its form alone
    (GOGAT 2-OG + Gln -> Glu, GS Glu -> Gln, GR GSSG -> GSH) is not a transfer."""
    pairs = [(c, CARRIER_PAIRS[c]) for c in ends if c in CARRIER_PAIRS]
    if not pairs:
        return frozenset()
    banned = set()
    for rid, r in graph.reactions.items():
        left = r.substrates - COFACTORS - CARRIERS
        right = r.products - COFACTORS - CARRIERS
        for c, form in pairs:
            opposite = ((c in r.substrates and form in r.products)
                        or (form in r.substrates and c in r.products))
            if opposite and left - {c, form} and right - {c, form}:
                banned.add(rid)
    return frozenset(banned)


def _enzyme_product(genes: FrozenSet[str], targets: FrozenSet[str], graph: SpeciesGraph,
                    max_steps: int, banned: FrozenSet[str]
                    ) -> Tuple[Optional[_Path], Tuple[str, ...]]:
    """Best path gene reaction -> ... -> target, and every gene with such a path."""
    found: Dict[str, _Path] = {}
    for gene in sorted(genes):
        starts: Dict[str, _Path] = {}
        for rid in sorted(graph.by_gene.get(gene, set()) - banned):
            reaction = graph.reactions[rid]
            entered = [(c, False) for c in reaction.products - COFACTORS]
            if _runs_backward(reaction):
                entered += [(c, True) for c in reaction.substrates - COFACTORS - reaction.products]
            for compound, backward in entered:
                path = _Path().then(rid, compound, backward)
                if compound not in starts or path.key < starts[compound].key:
                    starts[compound] = path
        reached = _walk(starts, graph, max_steps - 1, banned)
        path = _best(reached[t] for t in targets if t in reached)
        if path:
            found[gene] = path
    return _best(found.values()), tuple(sorted(found))


def _enzyme_substrate(genes: FrozenSet[str], targets: FrozenSet[str], graph: SpeciesGraph,
                      max_steps: int, banned: FrozenSet[str]
                      ) -> Tuple[Optional[_Path], Tuple[str, ...]]:
    """Best path target -> ... -> compound a gene reaction consumes, then that reaction."""
    reached = _walk({t: _Path() for t in targets}, graph, max_steps - 1, banned)
    found: Dict[str, _Path] = {}
    for gene in sorted(genes):
        candidates = []
        for rid in sorted(graph.by_gene.get(gene, set()) - banned):
            reaction = graph.reactions[rid]
            consumed = [(c, False) for c in reaction.substrates - COFACTORS]
            if _runs_backward(reaction):
                consumed += [(c, True) for c in reaction.products - COFACTORS]
            for compound, backward in consumed:
                if compound in reached and not _is_end_only(compound, reached[compound]):
                    # "" stands for the enzyme's side of the edge: the last node of every
                    # path is the edge's far end, never an intermediate
                    candidates.append(reached[compound].then(rid, "", backward))
        path = _best(candidates)
        if path:
            found[gene] = path
    return _best(found.values()), tuple(sorted(found))


def _success(kind: str, path: _Path, genes: Tuple[str, ...], also_opposite: bool,
             carrier_endpoint: bool) -> MatchResult:
    return MatchResult(ok=True, kind=kind, steps=len(path.reactions), reactions=path.reactions,
                       intermediates=path.nodes[:-1], genes=genes,
                       reversible=path.backward > 0, reason="", also_opposite=also_opposite,
                       carrier_endpoint=carrier_endpoint)


def _decide(kind: str, path: Optional[_Path], opposite_path: Optional[_Path],
            genes: Tuple[str, ...], carrier_endpoint: bool) -> MatchResult:
    """A gene edge's own reading against the opposite one (module docstring, gene edges)."""
    if not path:
        reason = SIGN_CONTRADICTS if opposite_path else NO_MATCH
        return replace(_fail(kind, reason), carrier_endpoint=carrier_endpoint)
    if opposite_path is None or len(opposite_path.reactions) > len(path.reactions):
        return _success(kind, path, genes, False, carrier_endpoint)
    if len(opposite_path.reactions) < len(path.reactions) or path.backward:
        # The opposite reading is more direct (gene -| its own product, matched only by a
        # longer loop back round to its substrate), or equally direct while the edge's own
        # reading needs KEGG's reverse direction: the edge contradicts the reaction.
        return replace(_fail(kind, SIGN_CONTRADICTS), carrier_endpoint=carrier_endpoint)
    # Equal length, own reading forwards. Paths are chosen fewest-backward-first, so the
    # opposite reading is forwards too only if no backward crossing was needed.
    return _success(kind, path, genes, opposite_path.backward == 0, carrier_endpoint)


def _match_gene(kind: str, sign: int, genes: FrozenSet[str], targets: FrozenSet[str],
                graph: SpeciesGraph, max_steps: int, banned: FrozenSet[str],
                carrier_endpoint: bool) -> MatchResult:
    same: Rule
    opposite: Rule
    same, opposite = ((_enzyme_product, _enzyme_substrate) if sign > 0
                      else (_enzyme_substrate, _enzyme_product))
    path, matched = same(genes, targets, graph, max_steps, banned)
    opposite_path = opposite(genes, targets, graph, max_steps, banned)[0]
    return _decide(kind, path, opposite_path, matched, carrier_endpoint)


def _reach(starts: FrozenSet[str], ends: FrozenSet[str], graph: SpeciesGraph, max_steps: int,
           banned: FrozenSet[str], forward_only: bool = False) -> Optional[_Path]:
    """Best walk of >= 1 reaction from any of ``starts`` to any of ``ends``."""
    reached = _walk({c: _Path() for c in starts}, graph, max_steps, banned, forward_only)
    return _best(reached[c] for c in ends if c in reached and reached[c].reactions)


def _match_metabolites(kind: str, sources: FrozenSet[str], targets: FrozenSet[str],
                       graph: SpeciesGraph, max_steps: int, banned: FrozenSet[str],
                       carrier_endpoint: bool) -> MatchResult:
    """Metabolite edges (module docstring, Direction): a fully forward source -> target path
    stands; a forward return only flags it (a synthesis/degradation cycle)."""
    forward = _reach(sources, targets, graph, max_steps, banned, forward_only=True)
    forward_return = _reach(targets, sources, graph, max_steps, banned, forward_only=True)
    if forward:
        return _success(kind, forward, (), forward_return is not None, carrier_endpoint)
    path = _reach(sources, targets, graph, max_steps, banned)
    if not path:
        return replace(_fail(kind, NO_MATCH), carrier_endpoint=carrier_endpoint)
    if forward_return and len(forward_return.reactions) <= len(path.reactions):
        return replace(_fail(kind, SIGN_CONTRADICTS), carrier_endpoint=carrier_endpoint)
    return _success(kind, path, (), forward_return is not None, carrier_endpoint)


def match_edge(src_type: str, tgt_type: str, sign: int, src: Hit, tgt: Hit,
               graph: SpeciesGraph, max_steps: int = 3) -> MatchResult:
    """Ground one curated edge in ``graph`` (see module docstring for the rules)."""
    if tgt_type not in COMPOUND_TYPES or src_type not in (GENE, METABOLITE) \
            or sign not in (1, -1):
        return _fail("", OUT_OF_SCOPE)

    if src_type == GENE:
        kind = ENZYME_PRODUCT if sign > 0 else ENZYME_SUBSTRATE
    else:
        kind = SUBSTRATE_PRODUCT
        if sign < 0:
            return _fail(kind, SIGN_CONTRADICTS)

    for hit in (src, tgt):
        if not hit.ids and hit.reason:
            return _fail(kind, hit.reason)
    targets = frozenset(tgt.ids) - COFACTORS
    sources = frozenset(src.ids) - COFACTORS if src_type == METABOLITE else frozenset()
    ends = targets | sources
    banned = _carrier_role_reactions(ends, graph)
    carrier_endpoint = bool(ends & CARRIERS)

    if src_type == GENE:
        return _match_gene(kind, sign, frozenset(src.ids), targets, graph, max_steps, banned,
                           carrier_endpoint)

    return _match_metabolites(kind, sources, targets, graph, max_steps, banned,
                              carrier_endpoint)
