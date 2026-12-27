r"""Candidate lists for the KEGG name resolver: what a node name could mean in KEGG.

The Haiku resolver picks one candidate per node (or none); the script only ever applies an id
from the list it built. Sources, in list order:

1. ``rules``: the rule routes' answer (``names.resolve_genes`` / ``resolve_compound``). A
   gene hit from route ``family`` or ``ko_name`` whose genes share one KO becomes that single KO
   entry; any other gene hit gives its genes. A foreign hit (another genome's gene) becomes
   the one KO its genes all share (``_one_ko``), only if the organism has a gene in it; another
   genome's ids are never listed. Its sources are ``("rules", <list>)`` with the list the
   route reads (``kegg_list``, ``ncbi`` or ``ko_list``); the foreign KO also carries
   ``rules_foreign:<org>`` (the other genome), which ``kegg_ground`` reads as the
   ``foreign_gene`` tag.
2. exact hits: a ``find`` hit whose symbol (or a compound name) equals the node name or the
   full name after ``names._norm``, or a gene symbol that is the node name plus a paralogue
   number (``PAL`` -> ``PAL3``, ``key\d+[a-z]?``), or whose description equals the full name.
   For genes the exact KOs come first: the KO entries whose symbol equals the node name, the
   full name or a symbol of a slash-joined list in either (``SOT16/17/18`` -> SOT16, SOT17,
   SOT18; ``_slash_symbols``), or whose definition equals the full name (``ko_list``), and the
   KOs of the exact gene hits (``kegg_find``).
3. for genes, KOs found by search: those whose ``list/ko`` definition holds every content word
   of the full name (``_content_words``: letter-letter hyphens removed, singular, no symbol,
   number or function word; at most ``MAX_CONTAINED_KOS``, fewest other words first;
   ``ko_list``), then the KOs of the other ``find`` hits (``kegg_find``).
4. the other ``find`` hits (``find/<org>/<query>``, ``find/compound/<query>``; source
   ``kegg_find``) in KEGG's order, the full name's queries before the node name's (a short
   node name matches many unrelated descriptions).

Every KO listed has >= 1 gene of the organism. Every KO comes before the other find hits'
genes, and exact KOs before exact genes: the cap drops those genes first.

Find queries: "/" reads as a space (KEGG answers 404 to a path with "/" in the query); text in
parentheses is dropped as an extra query (KEGG ANDs every word). A compound query, or a gene
full-name query, that finds nothing is retried once in the singular (``names._singular``:
KEGG find does not match plurals). An HTTP 400 or 404 answer to a find query is no
hit; any other error status means KEGG is unavailable.

Duplicates merge by id (sources joined, earliest place kept); at most ``MAX_CANDIDATES``.
Compound hits: a Generic compound (``names._specific`` is None) is a class, listed only when the
species' reactions use it and it is not in ``BLOCKED_CLASSES`` (``kind="class"``); a generic
stereo entry gives its usual specific form; anything else is ``kind="compound"``.

``trait_candidates`` lists compounds for a compound-content trait node from its wordings (the
rule answer ``trait_compound``, then the compound words with up to two leading words dropped).

``expand`` turns a pick into ids for the matcher: a gene -> itself; a KO -> every gene of the
organism in it (``link/ko/<org>``); a compound or class -> its ``Cxxxxx``.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import weakref
from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

from .client import KeggClient, KeggUnavailable
from .names import (BLOCKED_CLASSES, MAX_DROPPED_WORDS, _description_key, _keys, _ko_symbols,
                    _kos_of, _norm, _singular, _specific, _split_home,
                    _symbols_and_description, home_prefixes, resolve_compound, resolve_genes,
                    trait_compound, trait_compound_words)

MAX_CANDIDATES = 20
LABEL_MAX = 120
DESCRIPTION_MAX = 160
# Generic-or-not is one ``get/cpd`` per compound hit: look at no more than this many per node.
MAX_COMPOUNDS_EXAMINED = 40

# List order: the rules answer, exact KOs, exact hits, KOs found by search, the other hits.
# Every KO comes before the other find hits' genes, and exact KOs before exact genes: the
# ``MAX_CANDIDATES`` cap drops those genes first.
_TIER_RULES, _TIER_EXACT_KO, _TIER_EXACT, _TIER_SEARCH_KO, _TIER_REST = 0, 1, 2, 3, 4
# KOs whose definition contains every content word of the full name: at most this many.
MAX_CONTAINED_KOS = 5
# Gene route -> the list it reads.
FOREIGN_SOURCE = "rules_foreign:"   # + the other genome's code, on a foreign rules hit's KO
_VIA_SOURCE = {"kegg_symbol": "kegg_list", "ncbi": "ncbi", "family": "kegg_list",
               "ko_name": "ko_list"}
CLASS_DESCRIPTION = "KEGG generic compound (a class of compounds)"
# HTTP answers to a find query that mean "no hit" (KEGG cannot parse the query); any other
# error status (403 forbidden, 429 rate-limited, 5xx) is KEGG unavailable.
NO_HIT_STATUS = frozenset({400, 404})


@dataclass(frozen=True)
class Candidate:
    id: str            # "ath:AT5G13930" | "ko:K00660" | "cpd:C00223"
    kind: str          # "gene" | "ko" | "compound" | "class"
    label: str         # symbol(s) or compound names, <= LABEL_MAX characters
    description: str   # KEGG definition, <= DESCRIPTION_MAX characters
    sources: Tuple[str, ...]   # "rules", "kegg_find", "kegg_list", "ncbi", "ko_list"


def _trim(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def _candidate(cid: str, kind: str, label: str, description: str,
               sources: Iterable[str]) -> Candidate:
    return Candidate(cid, kind, _trim(label, LABEL_MAX), _trim(description, DESCRIPTION_MAX),
                     tuple(sources))


class _Pool:
    """Candidates by id, in (tier, first seen) order; a repeated id joins its sources."""

    def __init__(self) -> None:
        self._items: Dict[str, Tuple[int, int, Candidate]] = {}

    def __contains__(self, cid: str) -> bool:
        return cid in self._items

    def __len__(self) -> int:
        return len(self._items)

    def add(self, cand: Candidate, tier: int) -> None:
        old = self._items.get(cand.id)
        if old is None:
            self._items[cand.id] = (tier, len(self._items), cand)
            return
        old_tier, order, kept = old
        sources = tuple(dict.fromkeys(kept.sources + cand.sources))
        kept = Candidate(kept.id, kept.kind, kept.label or cand.label,
                         kept.description or cand.description, sources)
        self._items[cand.id] = (min(tier, old_tier), order, kept)

    def ordered(self) -> List[Candidate]:
        ranked = sorted(self._items.values(), key=lambda item: (item[0], item[1]))
        return [cand for _, _, cand in ranked][:MAX_CANDIDATES]


_PARENTHESISED = re.compile(r"\([^()]*\)")


def _query_forms(text: str) -> List[str]:
    """Find queries of one name: "/" as a space; then, if different, without parentheses."""
    text = " ".join(text.replace("/", " ").split())
    forms = [text] if text else []
    bare = " ".join(_PARENTHESISED.sub(" ", text).split())
    if bare and bare != text:
        forms.append(bare)
    return forms


def _queries(node: str, full_name: str) -> Tuple[List[str], List[str]]:
    """(node-name queries, full-name queries), each query once (case ignored)."""
    seen: Set[str] = set()
    out: Tuple[List[str], List[str]] = ([], [])
    for text, bucket in ((node.replace("_", " "), out[0]), (full_name or "", out[1])):
        for query in _query_forms(text):
            if query.casefold() not in seen:
                seen.add(query.casefold())
                bucket.append(query)
    return out


def _find_all(database: str, queries: List[str], client: KeggClient, retry_singular: bool,
              asked: Set[str]) -> List[Tuple[str, str]]:
    """Hits of each query in turn; a query finding nothing is retried once in the singular
    (``retry_singular``) unless that form is already among the ``asked`` queries."""
    hits: List[Tuple[str, str]] = []
    for query in queries:
        found = _find(database, query, client)
        if not found and retry_singular:
            single = _singular(query)
            if single.casefold() not in asked:
                asked.add(single.casefold())
                found = _find(database, single, client)
        hits += found
    return hits


def _find(database: str, query: str, client: KeggClient) -> List[Tuple[str, str]]:
    """(id, last field) of each ``find/<database>/<query>`` line; [] for no hit, and for an
    HTTP 400 or 404 answer (a query KEGG cannot parse). Any other failure, 403 and 429
    included, raises ``KeggUnavailable``."""
    try:
        text = client.get(f"find/{database}/{urllib.parse.quote_plus(query)}",
                          allow_empty=True)
    except KeggUnavailable as exc:
        cause = exc.__cause__
        if isinstance(cause, urllib.error.HTTPError) and cause.code in NO_HIT_STATUS:
            return []
        raise
    hits = []
    for line in text.splitlines():
        entry, _, field = line.partition("\t")
        if entry.strip() and field:
            hits.append((entry.strip(), field.split("\t")[-1].strip()))
    return hits


# ------------------------------------------------------------------ cached labels

_gene_lines: "weakref.WeakKeyDictionary[KeggClient, Dict[str, Dict[str, str]]]" = \
    weakref.WeakKeyDictionary()
_ko_heads: "weakref.WeakKeyDictionary[KeggClient, Dict[str, str]]" = weakref.WeakKeyDictionary()
_compound_names: "weakref.WeakKeyDictionary[KeggClient, Dict[str, str]]" = \
    weakref.WeakKeyDictionary()


def _gene_fields(org: str, client: KeggClient) -> Dict[str, str]:
    """Gene id -> last field of its ``list/<org>`` line (``"DFR, TT3; dihydroflavonol ..."``)."""
    per_client = _gene_lines.setdefault(client, {})
    if org not in per_client:
        fields: Dict[str, str] = {}
        for line in client.get(f"list/{org}").splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                fields[parts[0].strip()] = parts[-1].strip()
        per_client[org] = fields
    return per_client[org]


def _ko_symbol_text(client: KeggClient) -> Dict[str, str]:
    """KO id -> its symbols as listed (``"NOL, NYC1"``), from ``list/ko``."""
    if client not in _ko_heads:
        heads: Dict[str, str] = {}
        for line in client.get("list/ko").splitlines():
            ko, _, rest = line.partition("\t")
            ko = ko.strip()
            if not ko.startswith("ko:"):
                ko = "ko:" + ko
            head, sep, _ = rest.partition("; ")
            if sep:
                heads[ko] = head.strip()
        _ko_heads[client] = heads
    return _ko_heads[client]


def _compound_name_text(client: KeggClient) -> Dict[str, str]:
    """Compound id (``Cxxxxx``) -> its names as listed, from ``list/compound``."""
    if client not in _compound_names:
        names: Dict[str, str] = {}
        for line in client.get("list/compound").splitlines():
            cid, _, text = line.partition("\t")
            names[_bare_cpd(cid)] = text.strip()
        _compound_names[client] = names
    return _compound_names[client]


def _bare_cpd(cid: str) -> str:
    cid = cid.strip()
    return cid[len("cpd:"):] if cid.startswith("cpd:") else cid


# ------------------------------------------------------------------ genes

def _gene_candidate(gid: str, field: str, sources: Iterable[str]) -> Candidate:
    symbols, description = _symbols_and_description(field)
    label = ", ".join(symbols) or gid.split(":", 1)[-1]
    return _candidate(gid, "gene", label, description, sources)


def _ko_candidate(ko: str, client: KeggClient, sources: Iterable[str]) -> Candidate:
    _, definitions = _ko_symbols(client)
    return _candidate(ko, "ko", _ko_symbol_text(client).get(ko, ko), definitions.get(ko, ""),
                      sources)


def _one_ko(ids: FrozenSet[str], org: str, client: KeggClient) -> Optional[str]:
    """The KO when every gene of ``ids`` has exactly that one KO, else None (the foreign-gene
    rule: another genome's gene becomes this KO)."""
    kos = _kos_of(org, client)
    shared = {frozenset(kos.get(gid, ())) for gid in ids}
    if len(shared) != 1:
        return None
    (only,) = shared
    return next(iter(only)) if len(only) == 1 else None


def _org_has(ko: str, org: str, client: KeggClient) -> bool:
    return any(ko in kos for kos in _kos_of(org, client).values())


def _shared_ko(ids: FrozenSet[str], org: str, client: KeggClient) -> Optional[str]:
    """The one KO every gene of ``ids`` is in, or None."""
    kos = _kos_of(org, client)
    common: Optional[Set[str]] = None
    for gid in ids:
        mine = set(kos.get(gid, ()))
        common = mine if common is None else common & mine
    return next(iter(common)) if common and len(common) == 1 else None


def _name_keys(node: str, full_name: str, org: str, species: str) -> Set[str]:
    """Normalised names a symbol must equal to be an exact hit: the node name with and without
    a species (or the trait species' own) prefix, and the full name."""
    keys = set(_keys(node))
    if species:
        prefix, rest = _split_home(node, home_prefixes(species, org))
        if prefix:
            keys.add(_norm(rest))
    if full_name:
        keys |= _keys(full_name.strip())
    return {k for k in keys if k}


_SLASH_FIRST = re.compile(r"(.*[A-Z].*?)(\d+[A-Za-z]?)")       # "SOT16", "PAL1"
_SLASH_NUMBER = re.compile(r"\d+[A-Za-z]?")                    # "17", "2b"
_SLASH_SYMBOL = re.compile(r"[A-Za-z][A-Za-z0-9]*\d[A-Za-z0-9]*")   # "PAL2", "ST5A"


def _slash_symbols(text: str) -> List[str]:
    """Symbols of each slash-joined symbol list in ``text``: ``SOT16/17/18`` -> SOT16, SOT17,
    SOT18; ``PAL1/2`` and ``PAL1/PAL2`` -> PAL1, PAL2. The first part is a symbol ending in a
    number; a later part is a number (added to the first part's stem) or a symbol. A word whose
    parts are not all of that shape (``4-reductase/flavanone``) gives nothing."""
    out: List[str] = []
    for word in (text or "").split():
        word = word.strip("()[],;:")
        if "/" not in word:
            continue
        first, *later = word.split("/")
        match = _SLASH_FIRST.fullmatch(first)
        if not match or not later:
            continue
        symbols = [first]
        for part in later:
            if _SLASH_NUMBER.fullmatch(part):
                symbols.append(match.group(1) + part)
            elif _SLASH_SYMBOL.fullmatch(part):
                symbols.append(part)
            else:
                symbols = []
                break
        out += [s for s in symbols if s not in out]
    return out


_LETTER_HYPHEN = re.compile(r"(?<=[A-Za-z])-(?=[A-Za-z])")
_NON_WORD = re.compile(r"[^A-Za-z0-9]+")
_STOP_WORDS = frozenset({"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or",
                         "the", "to", "with"})
_definition_words: "weakref.WeakKeyDictionary[KeggClient, Dict[str, FrozenSet[str]]]" = \
    weakref.WeakKeyDictionary()


def _words(text: str) -> List[str]:
    """Words of ``text``, a hyphen between two letters removed (``ammonia-lyase`` ->
    ``ammonialyase``); any other non-alphanumeric character separates words."""
    return [w for w in _NON_WORD.split(_LETTER_HYPHEN.sub("", text or "")) if w]


def _content_words(full_name: str) -> Set[str]:
    """Content words of a full name, lower case and singular (``names._singular``): no
    function word, no number or symbol (a word with a digit, or an upper-case letter after
    its first: ``SOT16``, ``PAL``, ``ST5A``)."""
    out = set()
    for word in _words(full_name):
        if any(ch.isdigit() for ch in word) or any(ch.isupper() for ch in word[1:]):
            continue
        word = _singular(word.casefold())
        if word not in _STOP_WORDS:
            out.add(word)
    return out


def _ko_definition_words(client: KeggClient) -> Dict[str, FrozenSet[str]]:
    """KO id -> the words of its definition (lower case, singular), from ``list/ko``."""
    if client not in _definition_words:
        _, definitions = _ko_symbols(client)
        _definition_words[client] = {
            ko: frozenset(_singular(w.casefold()) for w in _words(text))
            for ko, text in definitions.items()}
    return _definition_words[client]


def _contained_kos(full_name: str, org_kos: Set[str], client: KeggClient) -> List[str]:
    """KOs with a gene of the organism (``org_kos``) whose definition holds every content word
    of ``full_name``: the closest definitions (fewest other words) first, then by id; at most
    ``MAX_CONTAINED_KOS``."""
    wanted = _content_words(full_name)
    if not wanted:
        return []
    found = [(len(words - wanted), ko) for ko, words in _ko_definition_words(client).items()
             if ko in org_kos and wanted <= words]
    return [ko for _, ko in sorted(found)[:MAX_CONTAINED_KOS]]


def gene_candidates(node: str, full_name: str, org: str, client: KeggClient,
                    species: str = "") -> List[Candidate]:
    """Candidate KEGG genes and KOs for a gene node in organism ``org`` (module docstring)."""
    pool = _Pool()

    hit = resolve_genes(node, full_name, org, client, species=species)
    if hit.ids and hit.foreign:
        sources = ("rules", f"{FOREIGN_SOURCE}{hit.org}", _VIA_SOURCE.get(hit.via, "kegg_list"))
        ko = _one_ko(hit.ids, hit.org, client)
        if ko and _org_has(ko, org, client):
            pool.add(_ko_candidate(ko, client, sources), _TIER_RULES)
    elif hit.ids:
        sources = ("rules", _VIA_SOURCE.get(hit.via, "kegg_list"))
        ko = (_shared_ko(hit.ids, org, client)
              if hit.via in ("family", "ko_name") else None)
        if ko:
            pool.add(_ko_candidate(ko, client, sources), _TIER_RULES)
        else:
            fields = _gene_fields(hit.org, client)
            for gid in sorted(hit.ids):
                pool.add(_gene_candidate(gid, fields.get(gid, ""), sources), _TIER_RULES)

    keys = _name_keys(node, full_name, org, species)
    for symbol in _slash_symbols(node.replace("_", " ")) + _slash_symbols(full_name or ""):
        keys |= _keys(symbol)
    wanted = _description_key(full_name) if full_name and full_name.strip() else ""

    node_queries, full_queries = _queries(node, full_name)
    asked = {q.casefold() for q in node_queries + full_queries}
    # full-name hits first: in the rest tier they come before the node name's
    found = (_find_all(org, full_queries, client, True, asked)
             + _find_all(org, node_queries, client, False, asked))
    bases = [k for k in keys if len(k) >= 3 and not k[-1].isdigit()]
    paralogue = (re.compile("(?:" + "|".join(re.escape(b) for b in sorted(bases))
                            + r")\d+[a-z]?") if bases else None)
    exact, rest = [], []
    for gid, field in found:
        symbols, description = _symbols_and_description(field)
        symbol_keys = {k for s in symbols for k in _keys(s)}
        is_exact = bool(symbol_keys & keys) or (
            paralogue is not None and any(paralogue.fullmatch(k) for k in symbol_keys)) or (
            wanted and _description_key(description) == wanted)
        (exact if is_exact else rest).append(_gene_candidate(gid, field, ("kegg_find",)))

    symbols_index, definitions = _ko_symbols(client)
    kos = {ko for key in keys for ko in symbols_index.get(key, ())}
    if wanted:
        kos |= {ko for ko, text in definitions.items() if _description_key(text) == wanted}
    gene_kos = _kos_of(org, client) if (kos or found or full_name) else {}
    org_kos = {ko for listed in gene_kos.values() for ko in listed}
    for ko in sorted(kos & org_kos):
        pool.add(_ko_candidate(ko, client, ("ko_list",)), _TIER_EXACT_KO)
    for cand in exact:   # the KOs of an exact hit are exact KOs
        for ko in sorted(gene_kos.get(cand.id, ())):
            pool.add(_ko_candidate(ko, client, ("kegg_find",)), _TIER_EXACT_KO)
    for cand in exact:
        pool.add(cand, _TIER_EXACT)

    for ko in _contained_kos(full_name, org_kos, client):
        pool.add(_ko_candidate(ko, client, ("ko_list",)), _TIER_SEARCH_KO)
    for cand in rest:
        for ko in sorted(gene_kos.get(cand.id, ())):
            pool.add(_ko_candidate(ko, client, ("kegg_find",)), _TIER_SEARCH_KO)
    for cand in rest:
        pool.add(cand, _TIER_REST)
    return pool.ordered()


# ------------------------------------------------------------------ compounds

def _compound_candidate(cid: str, names: str, client: KeggClient,
                        species_compounds: FrozenSet[str],
                        sources: Iterable[str]) -> Optional[Candidate]:
    """The candidate for compound ``cid`` (``Cxxxxx``), or None for a class the species does not
    use or a blocked class."""
    specific = _specific(cid, client)
    if specific is None:
        if cid not in species_compounds or cid in BLOCKED_CLASSES:
            return None
        return _candidate(f"cpd:{cid}", "class", names, CLASS_DESCRIPTION, sources)
    if specific != cid:   # a generic stereo entry: its usual specific form
        names = _compound_name_text(client).get(specific) or names
    return _candidate(f"cpd:{specific}", "compound", names, "", sources)


def compound_candidates(node: str, full_name: str, client: KeggClient,
                        species_compounds: FrozenSet[str]) -> List[Candidate]:
    """Candidate KEGG compounds and classes for a metabolite node (module docstring)."""
    species_compounds = frozenset(species_compounds or ())
    pool = _Pool()

    hit = resolve_compound(node, "M", client, full_name=full_name,
                           species_compounds=species_compounds)
    sources = ("rules",) if hit.via == "hormone_table" else ("rules", "kegg_list")
    listed = _compound_name_text(client)
    for cid in sorted(hit.ids):
        cand = _compound_candidate(cid, listed.get(cid, cid), client, species_compounds,
                                   sources)
        if cand:
            pool.add(cand, _TIER_RULES)

    node_queries, full_queries = _queries(node, full_name)
    asked = {q.casefold() for q in node_queries + full_queries}
    keys = {_norm(q) for q in node_queries + full_queries}
    found = (_find_all("compound", full_queries, client, True, asked)
             + _find_all("compound", node_queries, client, True, asked))
    keys |= {_norm(_singular(q)) for q in node_queries + full_queries}
    exact = [(c, n) for c, n in found if any(_norm(x) in keys for x in n.split("; "))]
    rest = [(c, n) for c, n in found if (c, n) not in exact]

    examined: Set[str] = set()
    for tier, hits in ((_TIER_EXACT, exact), (_TIER_REST, rest)):
        for raw, names in hits:
            cid = _bare_cpd(raw)
            if cid in examined:
                continue
            if len(pool) >= MAX_CANDIDATES or len(examined) >= MAX_COMPOUNDS_EXAMINED:
                return pool.ordered()
            examined.add(cid)
            cand = _compound_candidate(cid, names, client, species_compounds, ("kegg_find",))
            if cand:
                pool.add(cand, tier)
    return pool.ordered()


def trait_candidates(wordings: Iterable[str], client: KeggClient,
                     species_compounds: FrozenSet[str]) -> List[Candidate]:
    """Candidate compounds for a compound-content trait node, from each wording that passes
    ``trait_compound_words`` (node id, then phenotype): the rule answer ``trait_compound`` first
    (source ``rules``), then ``compound_candidates`` for the compound words and for them with
    one, then two leading words dropped (as ``trait_compound`` drops an organ or qualifier).
    Merged by id, at most ``MAX_CANDIDATES``."""
    species_compounds = frozenset(species_compounds or ())
    pool = _Pool()
    listed = _compound_name_text(client)
    forms: List[str] = []
    for wording in wordings:
        rest = trait_compound_words(wording)
        if rest is None:
            continue
        hit = trait_compound(wording, client, species_compounds)
        sources = ("rules",) if hit.via == "hormone_table" else ("rules", "kegg_list")
        for cid in sorted(hit.ids):
            cand = _compound_candidate(cid, listed.get(cid, cid), client, species_compounds,
                                       sources)
            if cand:
                pool.add(cand, _TIER_RULES)
        words = rest.split()
        for n in range(0, min(MAX_DROPPED_WORDS, len(words) - 1) + 1):
            form = " ".join(words[n:])
            if form.casefold() not in {f.casefold() for f in forms}:
                forms.append(form)
    for tier, form in enumerate(forms):
        for cand in compound_candidates(form, "", client, species_compounds):
            if len(pool) >= MAX_CANDIDATES and cand.id not in pool:
                break
            pool.add(cand, _TIER_EXACT if tier == 0 else _TIER_REST)
    return pool.ordered()


# ------------------------------------------------------------------ expand

def expand(pick: Candidate, org: str, client: KeggClient) -> FrozenSet[str]:
    """Ids the matcher uses for a picked candidate: a gene -> {its id}; a KO -> every ``org``
    gene in it; a compound or class -> {``Cxxxxx``}."""
    if pick.kind == "gene":
        return frozenset({pick.id})
    if pick.kind == "ko":
        return frozenset(gid for gid, kos in _kos_of(org, client).items() if pick.id in kos)
    if pick.kind in ("compound", "class"):
        return frozenset({_bare_cpd(pick.id)})
    raise ValueError(f"unknown candidate kind {pick.kind!r}")
