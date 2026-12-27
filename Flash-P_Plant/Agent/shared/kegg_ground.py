"""
Step 1.6, last command — ground biosynthetic edges the evidence reader left ungrounded in the
trait species' KEGG reactions (spec 2026-11-18 §4-§6). No model calls.

    python Agent/shared/kegg_ground.py <NET> [--apply] [--out PATH] [--finalise]

Run after `evidence_compare.py` (and again after every compare: a full compare rebuilds the
rows from the reader's records). Every run re-checks every still-ungrounded edge, not only new
ones; deterministic and cached, so it is idempotent for edges an earlier run already checked.
Only edge rows of `data/evidence.json` whose verification is `ungrounded` are looked at, and
of those only gene/metabolite -> metabolite/hormone edges (`kegg/match.py`), plus
gene/metabolite edges into a compound-content trait node (`metadata.phenotype_node`, else the
one PHENOTYPE node): when the node id, or failing that `metadata.phenotype` ("... Content in
<Species>"), names a compound amount (`kegg.names.trait_compound_words`), the trait node is
resolved as a compound and matched as that compound (`trait_as_compound`). A trait whose
wording has no measure word is dropped before KEGG's maps are read.
An edge that follows the species' reactions within 3 steps becomes
`verification: "database"` (grounded); `verification_reason` names the reactions and a `kegg`
record keeps the details, the reader's reason (`reader_reason`) and two tags counted
separately: `reader_rejected` (the reader judged it contradicted, or unsupported for a reason
other than an endpoint not named) and `foreign_gene` (a node named after another species'
gene, translated to the trait species' genes in the same KEGG orthology group); a third,
`carrier_endpoint`, marks an edge with a carrier end (glutamate, glutathione ...). The record
also names how each end was resolved: `gene_route` (pick_gene / pick_ko) and `compound_route`
per compound end (pick_compound / pick_class: a KEGG class compound the species' reactions use;
a hormone end keeps the hormone table's route, hormone_table, or name / specific_form /
full_name for a hormone the table lacks), the pick routes and hormone_table counted in the summary; `qualifier_dropped` lists the ends
("source"/"target") whose pick is a broader entry than the node (`broader`). Every other
in-scope row gets `kegg: {"reason": ...}`, except a row whose curated edge (same `eid`) has
since changed source, target or sign or gone: it is left untouched ("curated edge changed").
`judgement`, `judgement_reason`, `reader`, `doi`, `previous_doi` and all perturbation rows are
never changed.

Writes `data/evidence.json` (or `--out`); `--apply` also clears the `v: "q"` flag of rescued
edges in `curated_edges.json` (perturbation_dataset.json is never written). A species without a
KEGG genome, or KEGG unreachable: report and change nothing. Exit 0, or 2 when the network's
files cannot be read (or the flags cannot be written).

How nodes are resolved (the Haiku resolver, spec 2026-11-19): the genome is `kegg.choose_genome`
(own, else same genus, else same family). `kegg_prepare.py` has written
`data/kegg_batches/prepared.json` (each in-scope node's pick key, candidates, id and batch) and
the `flashp-kegg-resolver` agent a `batch_NN.out.json` (or `retry_NN.out.json`) per batch. Only
a prepared.json for the genome chosen now is read, and only the out files of the batches (and
retries) it lists. Each out record is checked: its id is an item of that batch and its pick one
of that item's candidates or `none`; valid ones are appended to the picks cache (`kegg.picks`)
with their candidates. Then every in-scope node is resolved from the cache by its key in
prepared.json, and a cached pick (`none` included) counts only when it is still one of the
node's candidates there and was made from the same candidate ids (`picks.same_candidates`): a
gene / KO / compound / class pick expands (`kegg.candidates.expand`) to the ids the matcher uses
(routes `pick_gene`, `pick_ko`, `pick_compound`, `pick_class`); `none` leaves the node
unresolved (`resolver: none`); a node without candidates is unresolved (`resolver: no
candidates`), as is one prepared.json does not list with its current type, full name and key
(`picks.pick_key`, which includes the resolver version) (`resolver: not prepared`). Hormone ends
keep the hormone table. A node with candidates but no valid pick: without `--finalise`, its item
goes into `retry_NN.json` (the batch format; listed in prepared.json), the script prints `retry
(<files>)` and exits 3, changing nothing in the network; with `--finalise`, or when the node was
already in a retry (one retry only), it is unresolved (`resolver: no pick`). An unknown
confidence word is stored as `probable`. A KO picked from a foreign rules hit (source
`rules_foreign:<org>`) is tagged `foreign_gene` (`foreign_organism`, `foreign_ko`;
`foreign_genes` empty) and counted in `rescued_foreign`. A pick with `broader: true` marks its
end in `qualifier_dropped`. Every in-scope row's `kegg` record (rescued or not) adds `resolver:
{source, target}` (each end: pick, reason, confidence and the candidates, or `hormone_table`),
`genome` and, for a relative's genome, `borrowed_genome: {code, level}`; the summary adds
`genome`, `borrowed_level`, `resolver_picks` and `rescued_borrowed`. Each row into a trait node
left unresolved gets `kegg: {"reason": "trait <reason>", "resolver": {"target": <the trait's
record>}}` and is counted in `checked` and `by_reason`. No genome, own or relative, or no
prepared.json for the chosen genome: report and change nothing (exit 0).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, NamedTuple, Optional, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cli_exit                                        # noqa: E402
import light_io                                        # noqa: E402
import verify_evidence as ve                           # noqa: E402
from evidence_compare import _SETTLED_REASON           # noqa: E402
from kegg import (GenomeChoice, KeggClient, KeggUnavailable, build_species_graph,   # noqa: E402
                  choose_genome)
from kegg.candidates import FOREIGN_SOURCE, Candidate, expand   # noqa: E402
from kegg.match import COMPOUND_TYPES, GENE, METABOLITE, match_edge   # noqa: E402
import kegg.picks as kegg_picks                                      # noqa: E402
from kegg.picks import append_picks, load_picks, pick_key, same_candidates   # noqa: E402
from kegg.names import (COMPOUND_NOT_RESOLVED, GENE_NOT_RESOLVED, CompoundHit,   # noqa: E402
                        GeneHit, _kos_of, _symbols_and_description, resolve_compound,
                        trait_compound_words)
from provenance import judge                           # noqa: E402
from provenance.resolve import CO_MENTIONED, DATABASE, UNGROUNDED, normalise_status   # noqa: E402
from schemas import NodeType                           # noqa: E402

STATUS_MEANING = "a KEGG reaction in the species' pathway maps grounds the edge"
_NOT_NAMED = "not named in the text"
CURATED_CHANGED = "curated edge changed"

# the Haiku resolver (module docstring)
BATCH_DIR = os.path.join("data", "kegg_batches")
RETRY_SIZE = 25                       # nodes per retry file, as kegg_prepare.BATCH_SIZE
EXIT_RETRY = 3
PICK_ROUTES = ("pick_gene", "pick_ko")
PICK_COMPOUND_ROUTES = ("pick_compound", "pick_class", "hormone_table")
CONFIDENCES = ("clear", "probable", "none")
NONE_PICKED = "resolver: none"
NO_PICK = "resolver: no pick"
NO_CANDIDATES = "resolver: no candidates"
NOT_PREPARED = "resolver: not prepared"


def reader_rejected(row: dict) -> bool:
    """Did the reader actively reject the claim? Contradicted, or unsupported for a reason
    other than an endpoint not named in the text (or a quote that could not be checked)."""
    j, reason = row.get("judgement", ""), row.get("judgement_reason", "") or ""
    if j == judge.CONTRADICTED:
        return True
    return (j == judge.UNSUPPORTED and not reason.startswith(_NOT_NAMED)
            and reason not in _SETTLED_REASON.values())


def _short_type(value) -> str:
    """``GENE`` / ``G`` -> ``G``; unknown -> ``""``."""
    name = light_io.normalise_node_type(value)
    try:
        return NodeType[name].value
    except (KeyError, TypeError):
        return ""


def _in_scope(src_type: str, tgt_type: str) -> bool:
    return src_type in (GENE, METABOLITE) and tgt_type in COMPOUND_TYPES


def _into_trait(row: dict, src_type: str, trait_node: Optional[str]) -> bool:
    """A gene/metabolite edge into the trait node (in scope only if the trait is a compound)."""
    return bool(trait_node) and row.get("t") == trait_node and src_type in (GENE, METABOLITE)


# What each in-scope node is resolved as (``Scope.nodes``; part of the picks cache key).
NODE_GENE, NODE_METABOLITE, NODE_TRAIT = "gene", "metabolite", "trait"


@dataclass(frozen=True)
class Scope:
    """The edges the KEGG step checks and the nodes it must resolve (``in_scope``)."""
    rows: List[Tuple[int, dict]]   # (row index, row): ungrounded, in scope (trait rows provisional)
    trait_node: Optional[str]      # the trait node when its wording passes the measure-word gate
    wordings: List[str]            # the trait wordings that pass the gate, in order
    nodes: Dict[str, str]          # node -> NODE_GENE | NODE_METABOLITE | NODE_TRAIT

    @property
    def trait_full_name(self) -> str:
        """The trait's wording for the resolver: the first wording that passes the gate."""
        return self.wordings[0].replace("_", " ") if self.wordings else ""


def in_scope(rows: List[dict], types: Dict[str, str],
             trait: Optional[Tuple[str, Tuple[str, ...]]] = None,
             curated: Optional[Dict[str, tuple]] = None) -> Scope:
    """The one scope rule, shared by ``kegg_prepare.py`` (which nodes need a pick) and
    ``_ground`` (which rows are checked). Rows: ungrounded, gene/metabolite -> metabolite/
    hormone, or gene/metabolite -> the trait node when one of its wordings (node id, then
    phenotype) passes ``trait_compound_words``. Nodes: every source; a metabolite target; the
    trait node (resolved as a compound); never a hormone (the hormone table), and nothing from
    a row whose curated edge changed (``curated``: eid -> (source, target, sign); ``_ground``
    skips those rows)."""
    wordings = [w for w in (trait[1] if trait else ()) if trait_compound_words(w) is not None]
    trait_node = trait[0] if wordings else None
    todo = [(i, r) for i, r in enumerate(rows)
            if normalise_status(r.get("verification", "")) == UNGROUNDED
            and (_in_scope(types.get(r.get("s"), ""), types.get(r.get("t"), ""))
                 or _into_trait(r, types.get(r.get("s"), ""), trait_node))]
    nodes: Dict[str, str] = {}
    for _, row in todo:
        if curated is not None and _changed(row, curated):
            continue
        s, t = row["s"], row["t"]
        nodes[s] = NODE_GENE if types[s] == GENE else NODE_METABOLITE
        if trait_node and t == trait_node:
            nodes[t] = NODE_TRAIT
        elif types[t] == METABOLITE:
            nodes[t] = NODE_METABOLITE
    return Scope(todo, trait_node, wordings, nodes)


class NetworkFiles(NamedTuple):
    """What the KEGG step reads from a network folder (``read_network``)."""
    evidence: dict
    rows: List[dict]                       # evidence.json edge rows
    species: str
    types: Dict[str, str]                  # node -> short type (G, M, H, P ...)
    trait: Optional[Tuple[str, Tuple[str, ...]]]   # (trait node, its wordings in order)
    full_names: Dict[str, str]             # Step 1 full names (``fn``)
    triples: Dict[str, tuple]              # eid -> (source, target, sign) of curated edges


def uncertain_resolver_identity(record: dict) -> bool:
    """A likely identity is a candidate, even if its biochemical route is signed."""
    return any(isinstance(end, dict) and end.get("confidence") == "probable"
               for end in (record.get("resolver") or {}).values())


def read_network(net: str) -> NetworkFiles:
    """Read ``curated_edges.json`` and ``evidence.json``; raises OSError, ValueError, KeyError,
    TypeError or AttributeError when they cannot be read."""
    curated = light_io.load(os.path.join(net, "data", "curated_edges.json"))
    with open(os.path.join(net, "data", ve.EVIDENCE_FILE), encoding="utf-8") as f:
        evidence = json.load(f)
    rows = evidence["edges"]
    for row in rows:
        if (row.get("reader_protocol") == 2 and row.get("verification") == DATABASE
                and uncertain_resolver_identity(row.get("kegg") or {})):
            row["verification"] = UNGROUNDED
            row["verification_reason"] = row.get("judgement_reason", "")
    metadata = curated.get("metadata") or {}
    species = metadata.get("species", "")
    types = {n: _short_type(t) for n, t in (curated.get("nodes") or {}).items()}
    trait_node = metadata.get("phenotype_node") or ""
    if not trait_node:
        phenotypes = [n for n, t in types.items() if t == NodeType.PHENOTYPE.value]
        trait_node = phenotypes[0] if len(phenotypes) == 1 else ""
    wordings = tuple(dict.fromkeys(w for w in (trait_node, metadata.get("phenotype") or "")
                                   if w))
    trait = (trait_node, wordings) if trait_node else None
    full_names = dict(curated.get("fn") or {})
    triples = {e["edge_id"]: _triple(e.get("source"), e.get("target"), e.get("sign"))
               for e in curated.get("edges") or [] if e.get("edge_id")}
    return NetworkFiles(evidence, rows, species, types, trait, full_names, triples)


def _empty_summary(org: Optional[str], release: str = "") -> dict:
    return {"organism": org, "release": release, "checked": 0, "rescued": 0,
            "rescued_rejected": 0, "rescued_foreign": 0, "rescued_reversible": 0,
            "rescued_also_opposite": 0, "rescued_carrier_endpoint": 0,
            "rescued_by_route": {r: 0 for r in PICK_ROUTES},
            "rescued_by_compound_route": {r: 0 for r in PICK_COMPOUND_ROUTES},
            "rescued_into_trait": 0, "rescued_qualifier_dropped": 0, "trait_compound": None,
            "by_reason": {}, "by_steps": {}}


def _triple(s, t, x) -> tuple:
    try:
        return s, t, int(x or 0)
    except (TypeError, ValueError):
        return s, t, x


def _changed(row: dict, curated: Dict[str, tuple]) -> bool:
    """Does the row's (s, t, x) no longer match the curated edge with its eid (or is that
    edge gone)? Rows without an eid are not checked."""
    eid = row.get("eid")
    return bool(eid) and curated.get(eid) != _triple(row.get("s"), row.get("t"), row.get("x"))


def _ground(rows: List[dict], types: Dict[str, str], full_names: Dict[str, str], org: str,
            client: KeggClient, curated: Dict[str, tuple],
            picks: "_Picks", trait: Optional[Tuple[str, Tuple[str, ...]]] = None
            ) -> Tuple[Dict[int, dict], dict]:
    """{row index: kegg record (rescue), {"reason"} or {"skip"}} and the summary. Raises
    KeggUnavailable before anything is decided if KEGG cannot be read. ``curated``: eid ->
    (source, target, sign) of the curated edges. ``trait``: (trait node id, its wordings in
    order: node id, then phenotype); edges into it are in scope when its pick resolves as a
    compound, else each gets the trait's reason. Wordings without a measure word are dropped
    before anything is read, so a non-compound trait adds nothing to check. ``picks``: the
    Haiku resolver's decisions."""
    scope = in_scope(rows, types, trait)
    wordings, trait_node, todo = scope.wordings, scope.trait_node, list(scope.rows)
    release = client.release()
    summary = _empty_summary(org, release)
    if not todo:
        return {}, summary
    graph = build_species_graph(org, client)
    species_compounds = frozenset(c for r in graph.reactions.values()
                                  for c in r.substrates | r.products)
    resolver = _Resolver(org, client, full_names, picks, species_compounds)
    trait_hit: Optional[CompoundHit] = None
    trait_unresolved: Optional[dict] = None   # the record of rows into an unresolved trait
    if trait_node and any(r.get("t") == trait_node for _, r in todo):
        trait_hit = resolver.trait_hit(trait_node)
        summary["trait_compound"] = {"wording": wordings[0], "ids": sorted(trait_hit.ids),
                                     "via": trait_hit.via}
        if not trait_hit.ids:
            trait_unresolved = {"reason": f"trait {trait_hit.reason}",
                                "resolver": {"target": resolver.end_record(trait_node,
                                                                           NODE_TRAIT)}}
            trait_hit = None
    into_trait: List[Tuple[int, dict]] = []
    if trait_hit is None:   # the trait is no compound: its edges stay out of scope
        into_trait = [(i, r) for i, r in todo
                      if not _in_scope(types.get(r.get("s"), ""), types.get(r.get("t"), ""))]
        todo = [(i, r) for i, r in todo
                if _in_scope(types.get(r.get("s"), ""), types.get(r.get("t"), ""))]
    results: Dict[int, dict] = {}
    reasons: Counter = Counter()
    steps: Counter = Counter()
    if trait_unresolved is not None:   # say why, rather than drop the rows silently
        for i, row in into_trait:
            key = CURATED_CHANGED if _changed(row, curated) else trait_unresolved["reason"]
            results[i] = ({"skip": CURATED_CHANGED} if key == CURATED_CHANGED
                          else json.loads(json.dumps(trait_unresolved)))
            reasons[key] += 1
        trait_checked = len(into_trait)
    else:
        trait_checked = 0
    for i, row in todo:
        if _changed(row, curated):
            results[i] = {"skip": CURATED_CHANGED}
            reasons[CURATED_CHANGED] += 1
            continue
        s, t = row["s"], row["t"]
        src_type, tgt_type = types[s], types[t]
        src, foreign = resolver.hit(s, src_type)
        as_trait = trait_hit is not None and t == trait_node
        if as_trait:
            tgt, tgt_type = trait_hit, METABOLITE
        else:
            tgt, _ = resolver.hit(t, tgt_type)
        result = match_edge(src_type, tgt_type, int(row.get("x") or 0), src, tgt, graph)
        extra = resolver.row_record(s, types[s], t, NODE_TRAIT if as_trait else types[t])
        if not result.ok:
            results[i] = {"reason": result.reason, **extra}
            reasons[result.reason] += 1
            continue
        record = {
            "organism": org, "release": release, "kind": result.kind, "steps": result.steps,
            "reactions": list(result.reactions), "intermediates": list(result.intermediates),
            "genes": list(result.genes), "kos": resolver.kos(result.genes),
            "gene_descriptions": {g: resolver.description(g) for g in result.genes},
            "gene_route": src.via if src_type == GENE else "",
            "compound_route": {end: hit.via for end, hit, end_type
                               in (("source", src, src_type), ("target", tgt, tgt_type))
                               if end_type != GENE},
            "trait_as_compound": as_trait,
            "qualifier_dropped": [end for end, node, hit in (("source", s, src),
                                                             ("target", t, tgt))
                                  if getattr(hit, "qualifier_dropped", False)
                                  or resolver.broader(node)],
            "reversible": result.reversible, "also_opposite": result.also_opposite,
            "foreign_gene": foreign is not None, "reader_rejected": reader_rejected(row),
            "carrier_endpoint": result.carrier_endpoint,
            "reader_reason": row.get("verification_reason", ""),
        }
        if foreign:
            record.update({"foreign_organism": foreign["organism"],
                           "foreign_genes": foreign["genes"], "foreign_ko": foreign["ko"]})
        record.update(extra)
        if row.get("reader_protocol") == 2:
            caution = []
            if record.get("reader_rejected") and row.get("judgement") == judge.CONTRADICTED:
                caution.append("reader reports contradictory direction")
            if set(row.get("flags") or []) & {"identity_mismatch", "orientation_mismatch", "related_trait", "unsigned_mechanism"}:
                caution.append("literature reports a different quantity, identity, or unsigned effect")
            if record.get("foreign_gene") or record.get("borrowed_genome"):
                caution.append("non-native identity or borrowed genome")
            if uncertain_resolver_identity(record):
                caution.append("resolver identity remains probable")
            if record.get("qualifier_dropped"):
                caution.append("broader chemical or gene identity")
            if record.get("also_opposite"):
                caution.append("reaction route also supports opposite direction")
            if caution:
                reason = "provisional KEGG candidate: " + "; ".join(caution)
                results[i] = {**record, "reason": reason}
                reasons[reason] += 1
                continue
        results[i] = record
        steps[str(result.steps)] += 1
        summary["rescued"] += 1
        summary["rescued_rejected"] += record["reader_rejected"]
        summary["rescued_foreign"] += record["foreign_gene"]
        summary["rescued_reversible"] += record["reversible"]
        summary["rescued_also_opposite"] += record["also_opposite"]
        summary["rescued_carrier_endpoint"] += record["carrier_endpoint"]
        summary["rescued_into_trait"] += as_trait
        summary["rescued_qualifier_dropped"] += bool(record["qualifier_dropped"])
        if record["gene_route"] in summary["rescued_by_route"]:
            summary["rescued_by_route"][record["gene_route"]] += 1
        for via in record["compound_route"].values():   # each compound end counts
            if via in summary["rescued_by_compound_route"]:
                summary["rescued_by_compound_route"][via] += 1
    summary["checked"] = len(todo) + trait_checked
    summary["by_reason"] = dict(sorted(reasons.items()))
    summary["by_steps"] = dict(sorted(steps.items()))
    return results, summary


# ------------------------------------------------------------------ the Haiku resolver

@dataclass(frozen=True)
class _Decision:
    """How one in-scope node is resolved: its candidates (prepared.json) and either a cached
    record with a valid pick (``pick`` may be ``none``) or the reason it has none."""
    candidates: List[dict]
    record: Optional[dict]
    unresolved: str        # "" when ``record`` picks a candidate; else the row reason


@dataclass(frozen=True)
class _Picks:
    """The Haiku resolver's decisions for one network, and the genome they were made in."""
    decisions: Dict[str, _Decision]
    genome: GenomeChoice

    @property
    def borrowed(self) -> Optional[dict]:
        level = self.genome.level
        return {"code": self.genome.code, "level": level} if level in ("genus", "family") \
            else None


def _candidate_ids(candidates: List[dict]) -> List[str]:
    return [c.get("id") for c in candidates if isinstance(c, dict)]


def _confidence(pick: str, word) -> str:
    """``none`` for a ``none`` pick; else ``clear`` or ``probable`` (an unknown word ->
    ``probable``)."""
    if pick == "none":
        return "none"
    return word if word in ("clear", "probable") else "probable"


def _valid_pick(pick, candidates: List[dict]) -> bool:
    return isinstance(pick, str) and (pick == "none" or pick in _candidate_ids(candidates))


class _Resolver:
    """Node -> KEGG hits, gene descriptions and KOs, each looked up once per run. Gene,
    metabolite and trait nodes come from the Haiku picks; hormone nodes keep the hormone table
    (``kegg.names.resolve_compound``)."""

    def __init__(self, org: str, client: KeggClient, full_names: Dict[str, str], picks: _Picks,
                 species_compounds: Optional[FrozenSet[str]] = None):
        self.org, self.client, self.full_names = org, client, full_names
        self.picks = picks
        self.species_compounds = species_compounds
        self._hits: Dict[str, object] = {}
        self._descriptions: Dict[str, Dict[str, str]] = {}

    def _picked(self, node: str) -> Optional[dict]:
        d = self.picks.decisions[node]
        if d.unresolved:
            return None
        return next(c for c in d.candidates if c.get("id") == d.record["pick"])

    def _from_pick(self, node: str, as_gene: bool):
        d = self.picks.decisions.get(node)
        reason = NOT_PREPARED if d is None else d.unresolved
        if not reason:
            c = self._picked(node)
            pick = Candidate(c["id"], c["kind"], c.get("label", ""), c.get("description", ""),
                             tuple(c.get("sources") or ()))
            ids = expand(pick, self.org, self.client)
            via = f"pick_{pick.kind}"
            if as_gene:
                return GeneHit(ids, self.org, False, "" if ids else GENE_NOT_RESOLVED, via)
            return CompoundHit(ids, via, "" if ids else COMPOUND_NOT_RESOLVED,
                               qualifier_dropped=self.broader(node))
        if as_gene:
            return GeneHit(frozenset(), self.org, False, reason)
        return CompoundHit(frozenset(), "", reason)

    def hit(self, node: str, node_type: str):
        """(hit, foreign record or None)."""
        if node not in self._hits:
            if node_type in (GENE, METABOLITE):
                hit = self._from_pick(node, node_type == GENE)
                self._hits[node] = (hit, self._foreign(node) if hit.ids else None)
            else:   # a hormone: the hormone table
                self._hits[node] = (resolve_compound(node, node_type, self.client,
                                                     self.full_names.get(node, ""),
                                                     self.species_compounds), None)
        return self._hits[node]

    def description(self, gene: str) -> str:
        if self.org not in self._descriptions:
            table = {}
            for line in self.client.get(f"list/{self.org}").splitlines():
                fields = line.split("\t")
                if len(fields) >= 2:
                    table[fields[0].strip()] = _symbols_and_description(fields[-1])[1].strip()
            self._descriptions[self.org] = table
        return self._descriptions[self.org].get(gene, "")

    def kos(self, genes) -> List[str]:
        table = _kos_of(self.org, self.client)
        return sorted({k for g in genes for k in table.get(g, ())})

    def _foreign(self, node: str) -> Optional[dict]:
        """A KO picked from a foreign rules hit (source ``rules_foreign:<org>``): the other
        genome, its genes (unknown here: empty) and the KO."""
        d = self.picks.decisions.get(node)
        picked = self._picked(node) if d and not d.unresolved else None
        for source in (picked or {}).get("sources") or ():
            if picked.get("kind") == "ko" and source.startswith(FOREIGN_SOURCE):
                return {"organism": source[len(FOREIGN_SOURCE):], "genes": [],
                        "ko": picked["id"]}
        return None

    def trait_hit(self, node: str) -> CompoundHit:
        return self._from_pick(node, as_gene=False)

    def broader(self, node: str) -> bool:
        """Was the node's pick a broader entry than the node (``qualifier_dropped``)?"""
        d = self.picks.decisions.get(node)
        return bool(d and not d.unresolved and d.record.get("broader") is True)

    def end_record(self, node: str, node_type: str):
        """The ``resolver`` record of one edge end."""
        d = self.picks.decisions.get(node)
        if d is None and node_type not in (GENE, METABOLITE, NODE_TRAIT):
            return "hormone_table"
        record = (d.record if d else None) or {}
        return {"pick": record.get("pick"),
                "reason": record.get("reason", "") if record else (d.unresolved if d
                                                                     else NOT_PREPARED),
                "confidence": record.get("confidence"),
                "candidates": [{k: c.get(k) for k in ("id", "label", "description", "sources")}
                               for c in (d.candidates if d else [])]}

    def row_record(self, s: str, s_type: str, t: str, t_type: str) -> dict:
        """What every in-scope row's ``kegg`` record adds: the resolver record and genome."""
        extra = {"resolver": {"source": self.end_record(s, s_type),
                              "target": self.end_record(t, t_type)},
                 "genome": self.picks.genome.code}
        if self.picks.borrowed:
            extra["borrowed_genome"] = self.picks.borrowed
        return extra


def _load_prepared(batch_dir: str, genome) -> Optional[dict]:
    """``prepared.json`` when it was written for ``genome`` (code and level), else None: a
    prepare run that failed (KEGG down) leaves an older one in place."""
    try:
        with open(os.path.join(batch_dir, "prepared.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), dict):
        return None
    chosen = data.get("genome")
    if not isinstance(chosen, dict) or (chosen.get("code"), chosen.get("level")) != \
            (genome.code, genome.level):
        return None
    return data


def _listed_files(prepared: dict) -> Dict[str, Dict[str, str]]:
    """{batch or retry tag: {item id: node}} for every file prepared.json lists."""
    files: Dict[str, Dict[str, str]] = {}
    for node, entry in prepared["nodes"].items():
        if isinstance(entry, dict) and entry.get("batch") and entry.get("id"):
            files.setdefault(entry["batch"], {})[entry["id"]] = node
    for tag, items in (prepared.get("retries") or {}).items():
        if isinstance(items, dict):
            files.setdefault(tag, {}).update(items)
    return files


def _current_key(genome: str, node: str, entry: dict) -> bool:
    """Was ``entry`` (a prepared.json node) keyed as ``pick_key`` keys it now? A prepare run
    under another resolver version (the agent's instructions changed) is not current."""
    return entry.get("key") == pick_key(genome, node, entry.get("full_name", ""),
                                         entry.get("node_type"))


def _read_answers(batch_dir: str, prepared: dict) -> List[dict]:
    """Valid out records as picks-cache records, one per node (a later file's wins). An
    out file prepared.json does not list, an unknown id, a node whose key is not this
    resolver version's (``_current_key``) or a pick outside that item's candidates is
    ignored."""
    nodes, genome = prepared["nodes"], prepared["genome"]["code"]
    records: Dict[str, dict] = {}
    for tag, ids in sorted(_listed_files(prepared).items()):
        try:
            with open(os.path.join(batch_dir, f"{tag}.out.json"), encoding="utf-8") as f:
                answers = json.load(f)
        except (OSError, ValueError):
            continue
        for answer in answers if isinstance(answers, list) else ():
            node = ids.get(answer.get("id")) if isinstance(answer, dict) else None
            entry = nodes.get(node) if node else None
            if not isinstance(entry, dict) or not _current_key(genome, node, entry):
                continue
            candidates = entry.get("candidates") or []
            pick = answer.get("pick")
            if not candidates or not _valid_pick(pick, candidates):
                continue
            records[node] = {
                "key": entry.get("key"), "genome": genome, "node": node,
                "full_name": entry.get("full_name", ""), "node_type": entry.get("node_type"),
                "candidates": candidates, "pick": pick,
                "reason": str(answer.get("reason") or ""),
                "confidence": _confidence(pick, answer.get("confidence")),
                "broader": pick != "none" and answer.get("broader") is True,
                "resolver_version": kegg_picks.RESOLVER_VERSION}
    return [records[n] for n in sorted(records)]


def _decide(scope: Scope, prepared: dict, cache: Dict[str, dict],
            full_names: Dict[str, str]) -> Tuple[Dict[str, _Decision], List[str]]:
    """{node: decision} for every node in scope, and the nodes that need a retry (candidates
    but no valid pick). The key and candidates come from prepared.json, never rebuilt."""
    decisions: Dict[str, _Decision] = {}
    missing: List[str] = []
    for node, node_type in sorted(scope.nodes.items()):
        full_name = (scope.trait_full_name if node_type == NODE_TRAIT
                     else full_names.get(node, ""))
        entry = prepared["nodes"].get(node)
        if not isinstance(entry, dict) or entry.get("node_type") != node_type \
                or entry.get("full_name") != full_name \
                or not _current_key(prepared["genome"]["code"], node, entry):
            decisions[node] = _Decision([], None, NOT_PREPARED)
            continue
        candidates = [c for c in entry.get("candidates") or [] if isinstance(c, dict)]
        if not candidates:
            decisions[node] = _Decision([], None, NO_CANDIDATES)
            continue
        record = cache.get(entry.get("key"))
        if record and _valid_pick(record.get("pick"), candidates) \
                and same_candidates(record, candidates):
            decisions[node] = _Decision(candidates, record,
                                        NONE_PICKED if record["pick"] == "none" else "")
        else:
            decisions[node] = _Decision(candidates, None, NO_PICK)
            missing.append(node)
    return decisions, missing


def _write_retries(batch_dir: str, prepared: dict, missing: List[str], species: str) -> List[str]:
    """``retry_NN.json`` files (the batch format) for ``missing``, listed in prepared.json."""
    retries = prepared.setdefault("retries", {})
    taken = set(retries) | {n[:-len(".json")] for n in os.listdir(batch_dir)
                            if n.startswith("retry_") and n.endswith(".json")
                            and not n.endswith(".out.json")}
    numbers = [int(t[len("retry_"):]) for t in taken if t[len("retry_"):].isdigit()]
    next_tag = max(numbers, default=0) + 1
    next_id = sum(len(v) for v in retries.values()) + 1
    genome = prepared["genome"]
    paths = []
    for start in range(0, len(missing), RETRY_SIZE):
        tag = f"retry_{next_tag:02d}"
        next_tag += 1
        items = []
        for node in missing[start:start + RETRY_SIZE]:
            entry = prepared["nodes"][node]
            items.append({"id": f"R{next_id:02d}", "node": node,
                          "node_type": entry["node_type"], "full_name": entry["full_name"],
                          "species": species, "candidates": entry["candidates"]})
            next_id += 1
        path = os.path.join(batch_dir, tag + ".json")
        _write_batch_json(path, {"network": prepared.get("network", ""), "batch": tag,
                                 "genome": genome["code"],
                                 "genome_species": genome.get("relative") or species,
                                 "species": species, "items": items})
        retries[tag] = {it["id"]: it["node"] for it in items}
        paths.append(path)
    _write_batch_json(os.path.join(batch_dir, "prepared.json"), prepared)
    return paths


def _write_batch_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:   # as kegg_prepare.py writes them
        json.dump(data, f, ensure_ascii=False, indent=1)


def _haiku_picks(files: "NetworkFiles", genome, client: KeggClient, batch_dir: str,
                 finalise: bool):
    """The decisions for every in-scope node, or an exit code when nothing may change
    (0: no current prepared.json; 3: retry files written)."""
    scope = in_scope(files.rows, files.types, files.trait, files.triples)
    if not scope.nodes:
        return _Picks({}, genome)
    prepared = _load_prepared(batch_dir, genome)
    if prepared is None:
        print(f"no prepared.json for KEGG genome {genome.code} in {batch_dir} "
              f"(run kegg_prepare.py first): nothing changed")
        return 0
    cache = load_picks(client.cache_dir)
    new = [r for r in _read_answers(batch_dir, prepared) if cache.get(r["key"]) != r]
    append_picks(client.cache_dir, new)
    cache.update({r["key"]: r for r in new})
    decisions, missing = _decide(scope, prepared, cache, files.full_names)
    retried = {node for items in (prepared.get("retries") or {}).values()
               if isinstance(items, dict) for node in items.values()}
    missing = [n for n in missing if n not in retried]   # one retry only: then "no pick"
    if missing and not finalise:
        paths = _write_retries(batch_dir, prepared, missing, files.species)
        print(f"{len(missing)} node(s) with candidates but no valid pick: one retry, then "
              f"--finalise; nothing changed")
        print(f"retry ({' '.join(paths)})")
        return EXIT_RETRY
    return _Picks(decisions, genome)


def _resolver_summary(summary: dict, picks: _Picks) -> None:
    summary["genome"] = picks.genome.code
    summary["borrowed_level"] = picks.borrowed["level"] if picks.borrowed else None
    counts = Counter(_confidence(d.record["pick"], d.record.get("confidence"))
                     for d in picks.decisions.values() if d.record)
    summary["resolver_picks"] = {c: counts[c] for c in CONFIDENCES}
    summary["rescued_borrowed"] = summary["rescued"] if picks.borrowed else 0


def _print_resolver(summary: dict, picks: _Picks) -> None:
    g = picks.genome
    borrowed = f", {g.level}: {g.relative}" if picks.borrowed else ""
    unresolved = Counter(d.unresolved for d in picks.decisions.values()
                         if d.unresolved and d.unresolved != NONE_PICKED)
    p = summary["resolver_picks"]
    print(f"KEGG genome {g.code}{borrowed}; resolver picks clear {p['clear']}, probable "
          f"{p['probable']}, none {p['none']}; unresolved "
          f"{json.dumps(dict(sorted(unresolved.items())))}; rescued with a borrowed genome "
          f"{summary['rescued_borrowed']}")


def _reason_text(org: str, record: dict) -> str:
    n = record["steps"]
    text = f"KEGG {org}: {' → '.join(record['reactions'])} ({n} step{'' if n == 1 else 's'})"
    if record.get("also_opposite"):
        text += ("; KEGG also supports the opposite sign" if record.get("gene_route")
                 else "; KEGG also has a route in the opposite direction")
    if "pick_class" in (record.get("compound_route") or {}).values():
        text += "; KEGG class compound"
    if record.get("qualifier_dropped"):
        text += "; qualifier dropped"
    return text


def ground_network(net: str, apply: bool = False, out: Optional[str] = None,
                   client: Optional[KeggClient] = None, finalise: bool = False,
                   batch_dir: Optional[str] = None, lineage=None) -> Tuple[int, dict]:
    """``batch_dir``: default ``<net>/data/kegg_batches``; ``lineage``: for
    ``choose_genome``."""
    default_out = os.path.join(net, "data", ve.EVIDENCE_FILE)
    out_path = out or default_out
    if apply and os.path.abspath(out_path) != os.path.abspath(default_out):
        print("--apply writes the network's flags; it cannot be used with --out", file=sys.stderr)
        return 2, _empty_summary(None)
    try:
        files = read_network(net)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"cannot read the network's curated_edges.json / evidence.json ({exc})",
              file=sys.stderr)
        return 2, _empty_summary(None)
    evidence, rows, species, types, trait, full_names, triples = files

    client = client or KeggClient()
    try:
        genome = choose_genome(species, client, lineage)
    except KeggUnavailable as exc:
        print(f"KEGG unavailable ({exc}): nothing changed")
        return 0, _empty_summary(None)
    if not genome.code:
        print(f"no KEGG genome (own or relative) for {species or 'an unnamed species'}: "
              f"KEGG grounding skipped")
        return 0, _empty_summary(None)
    org = genome.code
    picks = _haiku_picks(files, genome, client, batch_dir or os.path.join(net, BATCH_DIR),
                         finalise)
    if isinstance(picks, int):
        return picks, _empty_summary(org)

    try:
        results, summary = _ground(rows, types, full_names, org, client, triples, picks, trait)
    except KeggUnavailable as exc:
        print(f"KEGG unavailable ({exc}): nothing changed")
        return 0, _empty_summary(org)

    for i, row in enumerate(rows):
        if (normalise_status(row.get("verification", "")) == UNGROUNDED
                and "skip" not in results.get(i, {})):
            row.pop("kegg", None)      # a stale record from an earlier run
    for i, record in results.items():
        row = rows[i]
        if "skip" in record:
            continue
        if "reason" in record:
            row["kegg"] = record
            continue
        row["verification"] = DATABASE
        row["verification_reason"] = _reason_text(org, record)
        row["kegg"] = record

    t_rows = evidence.get("perturbations") or []
    e_sum, t_sum = ve.summarise(rows), ve.summarise(t_rows)
    evidence.setdefault("summary", {})
    evidence["summary"]["edges"] = e_sum
    evidence["summary"]["grounded"] = (e_sum[CO_MENTIONED] + t_sum[CO_MENTIONED]
                                       + e_sum[DATABASE] + t_sum[DATABASE])
    evidence.setdefault("metadata", {}).setdefault("status_meaning", {})[DATABASE] = \
        STATUS_MEANING
    _write_json(out_path, evidence)

    if apply:
        try:
            ve.apply_flags(net, rows, t_rows, skip_perturbations=True)
        except Exception as exc:                       # e.g. a schema error on write-back
            print(f"error writing flags: {exc}; evidence.json is written", file=sys.stderr)
            return 2, summary

    _resolver_summary(summary, picks)
    for i, record in sorted(results.items()):
        if "reason" not in record and "skip" not in record:
            r = rows[i]
            tags = [k for k in ("reader_rejected", "foreign_gene", "reversible", "also_opposite",
                                "carrier_endpoint", "trait_as_compound") if record[k]]
            route = f" [{record['gene_route']}]" if record["gene_route"] else ""
            print(f"  {r['s']} -> {r['t']} ({'+' if int(r['x']) > 0 else '-'}): "
                  f"{r['verification_reason']}{route}{' ' + ', '.join(tags) if tags else ''}")
    _print_resolver(summary, picks)
    _print_summary(summary)
    return 0, summary


def _write_json(path: str, data: dict) -> None:
    """Write through a temporary file in the same folder, then rename: a reader (or a crash)
    never sees a half-written evidence.json."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.part"   # per process (as kegg/ncbi.py), usual file mode
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _print_summary(s: dict) -> None:
    print(f"KEGG {s['organism']} ({s['release']}): checked {s['checked']} ungrounded "
          f"gene/metabolite -> metabolite/hormone (or compound-content trait) edges, "
          f"rescued {s['rescued']}")
    trait = s.get("trait_compound")
    if trait and trait["ids"]:
        print(f"trait {trait['wording']!r} as compound {', '.join(trait['ids'])} "
              f"[{trait['via']}]; rescued into the trait {s['rescued_into_trait']}, "
              f"qualifier dropped {s['rescued_qualifier_dropped']}")
    else:
        status = (f"trait {trait['wording']!r} not read as a compound" if trait
                  else "no ungrounded edge into the trait checked")
        print(f"{status}; qualifier dropped {s['rescued_qualifier_dropped']}")
    print(f"rescued by steps {json.dumps(s['by_steps'])}; reader-rejected "
          f"{s['rescued_rejected']}, other-species gene {s['rescued_foreign']}, reversible "
          f"{s['rescued_reversible']}, also opposite {s['rescued_also_opposite']}, "
          f"carrier end {s['rescued_carrier_endpoint']}")
    print(f"gene routes {json.dumps(s['rescued_by_route'])}; compound ends "
          f"{json.dumps(s['rescued_by_compound_route'])}")
    print(f"not rescued {json.dumps(s['by_reason'])}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Ground ungrounded biosynthetic edges in KEGG reactions (Step 1.6).")
    ap.add_argument("network")
    ap.add_argument("--apply", action="store_true",
                    help="also clear the v flag of rescued edges in curated_edges.json")
    ap.add_argument("--out", default=None, help="write evidence.json here instead")
    ap.add_argument("--finalise", action="store_true",
                    help="a node still without a valid pick is unresolved (no retry)")
    args = ap.parse_args(argv)
    return ground_network(args.network, args.apply, args.out, KeggClient(),
                          finalise=args.finalise)[0]


def cli(argv: Optional[List[str]] = None) -> None:
    """``main`` with ``exit code: N`` as the last output line (read through ``| tail``)."""
    cli_exit.run(lambda: main(argv))


if __name__ == "__main__":
    cli()
