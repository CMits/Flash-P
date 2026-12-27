"""Node name -> KEGG gene ids (``resolve_genes``) and KEGG compound ids (``resolve_compound``).

Deterministic lookups only, never fuzzy:

Genes. ``list/<org>`` gives one line per gene; its last field is ``SYM1, SYM2; description``.
Only the symbols before the first ``"; "`` count (a description is never searched for a
name; it only narrows a symbol shared by unrelated genes, see ``_narrow``). Names compare after
casefolding and dropping ``_ - .`` and spaces; a leading species prefix (``Os``, ``Ptr`` ...,
see ``SPECIES_PREFIX``) is also dropped, from the node name and from KEGG symbols alike, so
``OsLAX1`` and ``LAX1`` both meet the KEGG symbol ``LAX1``. A node whose prefix names another
species with a KEGG genome (``GmSGR1`` in a sorghum network) is looked up in that species and
flagged ``foreign``. When the caller passes the trait species, its own prefixes
(``home_prefixes``: built from the binomial, ``Eg``/``Egr``/``Eucgr`` for Eucalyptus grandis)
come first and always mean the trait species, so a network's own ``EgTPS1`` or ``BnaFAE1`` is
never foreign or "no genome". A node name may give several genes (paralogues sharing a symbol):
all count.
Route ``kegg_symbol`` uses the KEGG symbols above. Only when it finds nothing, route ``ncbi``
matches the same keys against NCBI Gene Symbol/Synonyms of the organism's taxid (``ncbi.py``)
and maps the GeneIDs to KEGG genes with ``conv/<org>/ncbi-geneid`` -- needed for organisms
whose KEGG gene list has no symbols (poplar). Same prefix handling and narrowing. Only when
both find nothing (node and full name), route ``family`` expands an unnumbered name to its
numbered paralogues (``C4H`` -> ``C4H1``, ``C4H2``), see ``_family``. Only when all three find
nothing, route ``ko_name`` matches the name against KEGG Orthology symbols (``list/ko``) and takes
every trait-species gene in the one KO it names, see ``_ko_name``; names of another species' or
a microbe's gene never take it.

Compounds. ``list/compound`` gives ``Cxxxxx<TAB>Name; Synonym; ...``. A node name first meets
the KEGG names exactly (after the same normalisation); only if nothing matches are leading
locant/stereo prefixes (``p-``, ``4-``, ``trans-``, ``(E)-``, ``L-`` ...) dropped on both sides.
KEGG "generic" entries (``COMMENT Generic compound``) are classes, not compounds: they are
dropped, unless the entry names its usual stereo form (``Usually trans-form [CPD:C01197]``),
which then stands in for it. A name is resolved only when exactly one compound remains.
Hormone classes and chlorophyll go through the fixed table ``hormones.json`` (active forms only).
Only when the node name finds nothing: route ``specific_form`` takes the one stereo-specific
form of a bare name that ties with KEGG's unspecified entry (``Glutamate`` -> L-glutamate), and
route ``full_name`` reads Step 1's full name (``_full_name_candidates``, ``_resolve_full_name``).
Only when all four find nothing, and only when the caller passes the compounds the trait
species' reactions use, route ``kegg_class`` accepts a generic entry after all: the node name,
then each full-name candidate, as is, singular, then with one and then two leading words
dropped (each also singular; never the last word, ``_class_forms``); the first form that meets
generic entries used by the species decides, and only if it meets exactly one
(``_resolve_class``). A hit found by dropping a word is tagged ``qualifier_dropped``. No word
list is consulted: only a Generic compound the species' reactions use can be met, which is what
keeps the dropping safe. Hormone-typed nodes (H) never take it.
Broad hub classes (``BLOCKED_CLASSES``: amino acid, fatty acid, protein, sugar) never count here.
``trait_compound`` reads a compound-content trait ("Seed Glucosinolate Content", "Lignin Content
in Poplar") as the compound node it measures: a trailing "in <species>" clause and the measure
word dropped; the name routes of ``resolve_compound`` on the rest, then with one, then two
leading words dropped (organ words in any wording: "Leaves", "Berry"; never the last word);
only then the class route once on the whole rest (its own drops: at most two words in all).
"""

from __future__ import annotations

import json
import re
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

from . import ncbi
from .client import _HYBRID_MARKERS, KeggClient, organism_for, taxid_for

GENE_NOT_RESOLVED = "gene not resolved"
COMPOUND_NOT_RESOLVED = "compound not resolved"

HORMONE_TABLE_FILE = Path(__file__).resolve().parent / "hormones.json"

# Currency metabolites and cofactors: never a matched compound or a walk intermediate.
COFACTORS: FrozenSet[str] = frozenset({
    "C00001",  # H2O
    "C00002",  # ATP
    "C00003",  # NAD+
    "C00004",  # NADH
    "C00005",  # NADPH
    "C00006",  # NADP+
    "C00007",  # O2
    "C00008",  # ADP
    "C00009",  # phosphate
    "C00010",  # CoA
    "C00011",  # CO2
    "C00013",  # diphosphate
    "C00014",  # NH3
    "C00015",  # UDP
    "C00080",  # H+
    "C00019",  # S-adenosyl-L-methionine
    "C00021",  # S-adenosyl-L-homocysteine
    "C00026",  # 2-oxoglutarate
    "C00042",  # succinate
    "C00027",  # H2O2
    "C00029",  # UDP-glucose
    "C00024",  # acetyl-CoA
    "C00083",  # malonyl-CoA
    "C00020",  # AMP
})

# Group carriers, redox shuttles and amino donors: never a walk intermediate (they would bridge
# unrelated pathways: pyruvate -> ThPP -> anything ThPP touches), but they MAY be the matched
# compound when a node names them (glutathione content, folate levels).
CARRIERS: FrozenSet[str] = frozenset({
    "C00068",  # thiamin diphosphate
    "C05125",  # 2-(alpha-hydroxyethyl)thiamine diphosphate
    "C00101",  # tetrahydrofolate
    "C00143",  # 5,10-methylenetetrahydrofolate
    "C00234",  # 10-formyltetrahydrofolate
    "C00440",  # 5-methyltetrahydrofolate
    "C00445",  # 5,10-methenyltetrahydrofolate
    "C15972",  # enzyme N6-(lipoyl)lysine
    "C15973",  # enzyme N6-(dihydrolipoyl)lysine
    "C16255",  # S-acetyldihydrolipoyllysine (E2)
    "C00229",  # acyl-carrier protein
    "C00051",  # glutathione
    "C00127",  # glutathione disulfide
    "C00016",  # FAD
    "C01352",  # FADH2
    "C00399",  # ubiquinone
    "C00390",  # ubiquinol
    "C02061",  # plastoquinone
    "C16693",  # plastoquinol
    "C00025",  # L-glutamate (amino donor in transaminations)
    "C00064",  # L-glutamine (amide donor in amidotransfers)
})

# A carrier and the form it turns into when it hands its group on (KEGG ids verified against
# list/compound 2026-11-18). When the carrier is an edge's end, a reaction with the carrier on
# one side and this form on the other is its carrier role (transamination, amidotransfer,
# redox shuttle), not its biosynthesis or use as a compound, and is never crossed.
CARRIER_PAIRS: Dict[str, str] = {
    "C00025": "C00026",   # L-glutamate -> 2-oxoglutarate
    "C00064": "C00025",   # L-glutamine -> L-glutamate
    "C00051": "C00127",   # glutathione -> glutathione disulfide
}

# Gene-name species prefix -> KEGG organism (None: that species has no KEGG genome here).
SPECIES_PREFIX: Dict[str, Optional[str]] = {
    "Ptr": "pop", "Pt": "pop",
    "Os": "osa", "Sl": "sly", "Zm": "zma", "Sb": "sbi", "Ta": "taes", "Gm": "gmx",
    "Bn": "bna", "Nt": "nta", "Ca": "cann", "Md": "mdm", "Mt": "mtr", "At": "ath",
    "St": "sot", "Hv": None,
}
_PREFIXES = sorted(SPECIES_PREFIX, key=len, reverse=True)   # Ptr before Pt

_SYMBOL_FIELD = re.compile(r"^[^\s,]+(, [^\s,]+)*$")   # "DFR, TT3", "PHO1;H1" (no spaces)
_DROP = re.compile(r"[\s_.\-]")
# One leading stereo/locant descriptor: "(E)-", "(2S)-", "(+)-", "4-", "3,4-", "p-", "L-",
# "R-", "trans-", "alpha-". Never element or substituent prefixes (N-, O-, S-, Se-, Mg-, Fe-,
# Co-): those name a different compound. Single letters are case-sensitive; a bare "S-" is
# never stripped (in KEGG names it is the sulfur substituent: S-Adenosyl-, S-Methyl-), so S
# counts only in parentheses: "(S)-", "(2S)-".
_STEREO_PAREN = r"\((?:[0-9]*[RSEZ](?:,[0-9]*[RSEZ])*|[+-]|[+-]/[+-]|RS|SR)\)"
_LEADING_DESCRIPTOR = re.compile(
    r"^(?:" + _STEREO_PAREN + r"|[0-9][0-9',]*|[ompDLRZE]|(?i:cis|trans|alpha|beta))-(?=.)")
_USUAL_FORM = re.compile(r"Usually [\w-]+[ -]form \[CPD:(C\d{5})\]")


@dataclass(frozen=True)
class GeneHit:
    ids: FrozenSet[str]
    org: str
    foreign: bool
    reason: str
    via: str = ""   # "kegg_symbol" | "ncbi" | "family" | "ko_name" ("" when unresolved)


@dataclass(frozen=True)
class CompoundHit:
    ids: FrozenSet[str]
    via: str      # "name" | "hormone_table" | "specific_form" | "full_name" | "kegg_class"
    reason: str
    qualifier_dropped: bool = False   # kegg_class only: found after dropping a leading qualifier


def _norm(name: str) -> str:
    return _DROP.sub("", (name or "").casefold())


def _split_prefix(name: str) -> Tuple[Optional[str], str]:
    """``OsLAX1`` -> ``("Os", "LAX1")``; ``CAD`` / ``Catalase`` -> ``(None, name)``.

    The prefix must have its usual case and be followed by an upper-case letter or digit
    (``OsbHLH``/``OsbZIP`` are the lower-case exceptions), and >= 2 characters must remain.
    """
    for prefix in _PREFIXES:
        rest = name[len(prefix):]
        if name.startswith(prefix) and len(rest) >= 2 and (
                rest[0].isupper() or rest[0].isdigit() or rest.startswith(("bHLH", "bZIP"))):
            return prefix, rest
    return None, name


def home_prefixes(species: str, org: Optional[str] = None) -> FrozenSet[str]:
    """Gene-name prefixes of the trait species' own genes, from its binomial "Genus species":
    G+s, G+sp, G+spe (``Eg``, ``Egr``, ``Egra``) and genus-3 + species-2 (``Eucgr``,
    ``Glyma``, ``Bradi``), first letter upper, rest lower; plus every ``SPECIES_PREFIX`` key that
    maps to the species' KEGG genome (``org``, else the fixed ``ORGANISM`` table: ``Ptr``/``Pt``
    for poplar). A hybrid ("Mentha x piperita") uses the epithet after the marker. Further
    words (subspecies, cultivar) are ignored. Empty for fewer than two words."""
    words = (species or "").split()
    if len(words) >= 2 and words[1].lower() in _HYBRID_MARKERS:
        words = [words[0]] + words[2:]
    if len(words) < 2:
        return frozenset()
    genus, epithet = words[0].lower(), words[1].lower()
    raw = {genus[0] + epithet[:1], genus[0] + epithet[:2], genus[0] + epithet[:3],
           genus[:3] + epithet[:2]}
    prefixes = {p[0].upper() + p[1:] for p in raw if len(p) >= 2}
    org = org or organism_for(species)
    if org:
        prefixes |= {key for key, value in SPECIES_PREFIX.items() if value == org}
    return frozenset(prefixes)


# A leading subgenome / chromosome tag after a home prefix: Brassica napus BnaA08.FAE1,
# BnaC03.MYB56, BnaA.FAE1, BnaAn.FAE1 (every B. napus name in the networks, 2026-11-19, uses
# a dot here).
_SUBGENOME_TAG = re.compile(r"^[AC](?:n|\d{2})?\.")
# A home prefix splits a name only when at least this many characters remain: "CaM1" in
# Capsicum annuum and "PsaD1" in Pisum sativum stay whole (never "M1", "D1").
_MIN_HOME_REST = 3


def _split_home(name: str, home: FrozenSet[str]) -> Tuple[Optional[str], str]:
    """``EgTPS1`` with Eucalyptus grandis' ``home`` prefixes -> ``("Eg", "TPS1")``; no home
    prefix -> ``(None, name)``. Longest prefix first; as ``_split_prefix``, but a dot may
    also follow the prefix (``Bna.FAE1``) and >= 3 characters must remain (``_MIN_HOME_REST``).
    A leading subgenome/chromosome tag is then dropped (``BnaA08.FAE1`` -> ``FAE1``), if
    >= 2 characters are left after it."""
    for prefix in sorted(home, key=len, reverse=True):
        rest = name[len(prefix):]
        if name.startswith(prefix) and len(rest) >= _MIN_HOME_REST and (
                rest[0].isupper() or rest[0].isdigit() or rest[0] == "."
                or rest.startswith(("bHLH", "bZIP"))):
            untagged = _SUBGENOME_TAG.sub("", rest, count=1)
            return prefix, untagged if len(untagged) >= 2 else rest
    return None, name


def _keys(name: str) -> Set[str]:
    """Normalised lookup keys of a symbol or node name: as written, and without its prefix."""
    prefix, rest = _split_prefix(name)
    keys = {_norm(name)}
    if prefix:
        keys.add(_norm(rest))
    return {k for k in keys if k}


# ------------------------------------------------------------------ indices (one per client)

_gene_index: "weakref.WeakKeyDictionary[KeggClient, Dict[str, tuple]]" = \
    weakref.WeakKeyDictionary()
_ncbi_index: "weakref.WeakKeyDictionary[KeggClient, Dict[str, tuple]]" = \
    weakref.WeakKeyDictionary()
_ko_index: "weakref.WeakKeyDictionary[KeggClient, Dict[str, Dict[str, Set[str]]]]" = \
    weakref.WeakKeyDictionary()
_compound_index: "weakref.WeakKeyDictionary[KeggClient, Tuple[dict, dict]]" = \
    weakref.WeakKeyDictionary()
_compound_tables_index: "weakref.WeakKeyDictionary[KeggClient, Tuple[dict, dict]]" = \
    weakref.WeakKeyDictionary()
_ko_symbol_index: "weakref.WeakKeyDictionary[KeggClient, Tuple[dict, dict]]" = \
    weakref.WeakKeyDictionary()


def _symbols_and_description(field: str) -> Tuple[Iterable[str], str]:
    """``"DFR, TT3; dihydroflavonol 4-reductase"`` -> ``(["DFR", "TT3"], "dihydroflavonol ...")``.

    The symbol list ends at the first ``"; "`` (a symbol may itself hold ``;``: ``PHO1;H1``);
    a description without one (``nucleosome assembly protein 1;2``) carries no symbol.
    """
    head, sep, description = field.partition("; ")
    head = head.strip()
    if not sep or not _SYMBOL_FIELD.match(head):
        return (), field
    return head.split(", "), description


def _description_key(text: str) -> str:
    """Comparable form of a description or full name: no parentheses, letters/digits only."""
    return re.sub(r"[^0-9a-z]", "", re.sub(r"\([^()]*\)", "", (text or "").casefold()))


def _genes_of(org: str, client: KeggClient) -> Tuple[Dict[str, Set[str]], Dict[str, str]]:
    """(normalised symbol -> gene ids, gene id -> description key) for one organism."""
    per_client = _gene_index.setdefault(client, {})
    if org not in per_client:
        index: Dict[str, Set[str]] = {}
        descriptions: Dict[str, str] = {}
        for line in client.get(f"list/{org}").splitlines():
            fields = line.split("\t")
            if len(fields) < 2:
                continue
            gene = fields[0].strip()
            symbols, description = _symbols_and_description(fields[-1])
            descriptions[gene] = _description_key(description)
            for symbol in symbols:
                for key in _keys(symbol):
                    index.setdefault(key, set()).add(gene)
        per_client[org] = (index, descriptions)
    return per_client[org]


def _ncbi_genes_of(org: str, client: KeggClient) -> Tuple[Dict[str, Set[str]], Dict[str, str]]:
    """(normalised NCBI Symbol/Synonym -> KEGG gene ids, KEGG gene id -> NCBI description key).

    GeneIDs without a KEGG gene in ``conv/<org>/ncbi-geneid`` are left out.
    """
    per_client = _ncbi_index.setdefault(client, {})
    if org not in per_client:
        index: Dict[str, Set[str]] = {}
        descriptions: Dict[str, str] = {}
        taxid = taxid_for(org, client)
        if taxid is not None:
            to_kegg: Dict[str, Set[str]] = {}
            for line in client.get(f"conv/{org}/ncbi-geneid").splitlines():
                pair = line.strip().split("\t")
                if len(pair) != 2:
                    continue
                ncbi_id = next((p for p in pair if p.startswith("ncbi-geneid:")), None)
                kegg_id = next((p for p in pair if p.startswith(f"{org}:")), None)
                if ncbi_id and kegg_id:
                    to_kegg.setdefault(ncbi_id[len("ncbi-geneid:"):], set()).add(kegg_id)
            for gene_id, symbol, synonyms, description in ncbi.gene_rows(taxid,
                                                                         client.cache_dir):
                kegg_ids = to_kegg.get(gene_id)
                if not kegg_ids:
                    continue
                for kegg_id in kegg_ids:
                    descriptions[kegg_id] = _description_key(description)
                for name in (symbol, *synonyms):
                    if name:
                        for key in _keys(name):
                            index.setdefault(key, set()).update(kegg_ids)
        per_client[org] = (index, descriptions)
    return per_client[org]


def _strip_descriptors(name: str) -> str:
    while True:
        shorter = _LEADING_DESCRIPTOR.sub("", name, count=1)
        if shorter == name:
            return name
        name = shorter


def _compounds(client: KeggClient) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """(exact normalised name -> ids, descriptor-stripped normalised name -> ids)."""
    if client not in _compound_index:
        exact: Dict[str, Set[str]] = {}
        stripped: Dict[str, Set[str]] = {}
        for line in client.get("list/compound").splitlines():
            cid, _, names = line.partition("\t")
            cid = cid.strip()
            if cid.startswith("cpd:"):
                cid = cid[len("cpd:"):]
            for name in names.split("; "):
                name = name.strip()
                if not name:
                    continue
                exact.setdefault(_norm(name), set()).add(cid)
                stripped.setdefault(_norm(_strip_descriptors(name)), set()).add(cid)
        _compound_index[client] = (exact, stripped)
    return _compound_index[client]


def _specific(cid: str, client: KeggClient) -> Optional[str]:
    """The compound id to use for ``cid``: itself, its usual stereo form if ``cid`` is a
    generic stereo entry, or None if ``cid`` is a generic class (Sugar, Flavonoid, ROS ...)."""
    entry = client.get(f"get/cpd:{cid}")
    comment, in_comment = [], False
    for line in entry.splitlines():
        label = line[:12].strip()
        if label:
            in_comment = label == "COMMENT"
        if in_comment:
            comment.append(line[12:].strip())
    if not any(c.startswith("Generic compound") for c in comment):
        return cid
    for c in comment:
        usual = _USUAL_FORM.search(c)
        if usual:
            return usual.group(1)
    return None


def _hormone_table() -> Dict[str, FrozenSet[str]]:
    table = json.loads(HORMONE_TABLE_FILE.read_text(encoding="utf-8"))
    spellings: Dict[str, FrozenSet[str]] = {}
    for row in table.values():
        for spelling in row["spellings"]:
            spellings[_norm(spelling)] = frozenset(row["active"])
    return spellings


_HORMONES = _hormone_table()


# ------------------------------------------------------------------ compounds: extra routes

# One true stereo descriptor at the start of a KEGG primary name: "L-", "D-", "(S)-",
# "(2R,3S)-", "(+)-", "(+/-)-", "(E)-", "(2Z)-". Never alpha-/beta-/cis-/trans-: alpha- and
# beta-carotene (or -tocopherol) are different compounds, not forms of one.
_SPECIFIC_FORM = re.compile(r"^(?:\((?:\d*[RS](?:,\d*[RS])*|[+-]|[+-]/[+-]|\u00b1"
                            r"|\d*[EZ](?:,\d*[EZ])*)\)|[LDld])-(?=.)")
# A full-name piece split at these; a piece starting with an article is a description.
_LIST_SEPARATOR = re.compile(r",\s|;\s|\s(?:and|or)\s")
_ARTICLE_START = re.compile(r"(?i)(?:the|a|an)\s")
_ARTICLE_INSIDE = re.compile(r"\s(?:the|a|an)\s")
_PARENTHESIS = re.compile(r"\s\(([^()]*)\)")
_NUMBER_SUFFIX = re.compile(r"[-\s]\d+$")


def _canon(name: str) -> str:
    """``_norm`` plus pyrophosphate ~ diphosphate and "-ic acid" ~ "-ate" (malic acid ~
    malate), applied to KEGG names and full-name candidates alike."""
    return _norm(name).replace("pyrophosphate", "diphosphate").replace("icacid", "ate")


def _compound_tables(client: KeggClient) -> Tuple[Dict[str, str], Dict[str, Set[str]]]:
    """(compound id -> primary KEGG name, ``_canon`` name or synonym -> ids)."""
    if client not in _compound_tables_index:
        primary: Dict[str, str] = {}
        canon: Dict[str, Set[str]] = {}
        for line in client.get("list/compound").splitlines():
            cid, _, names = line.partition("\t")
            cid = cid.strip()
            if cid.startswith("cpd:"):
                cid = cid[len("cpd:"):]
            listed = [n.strip() for n in names.split("; ") if n.strip()]
            if listed:
                primary[cid] = listed[0]
            for name in listed:
                canon.setdefault(_canon(name), set()).add(cid)
        _compound_tables_index[client] = (primary, canon)
    return _compound_tables_index[client]


def _prefer_specific(ids: Set[str], client: KeggClient) -> Optional[str]:
    """Route ``specific_form``: exactly two compounds, KEGG's unspecified entry (Glutamate) and
    one stereo-specific form whose primary name is that name plus a descriptor (L-Glutamate,
    which lists the bare name as a synonym) -> the specific form. Any other tie: None."""
    primary, _ = _compound_tables(client)
    specific = [c for c in ids if _SPECIFIC_FORM.match(primary.get(c, ""))]
    unspecified = [c for c in ids if c not in specific]
    if len(specific) == 1 and len(unspecified) == 1:
        bare = _SPECIFIC_FORM.sub("", primary[specific[0]], count=1)
        if _canon(bare) == _canon(primary.get(unspecified[0], "")):
            return specific[0]
    return None


def _lookup_compound(key: str, index: Dict[str, Set[str]],
                     client: KeggClient) -> Tuple[str, FrozenSet[str], bool]:
    """(``"nohit"`` | ``"generic"`` | ``"id"`` | ``"ambiguous"``, ids, took the specific form)."""
    found = index.get(key)
    if not found:
        return "nohit", frozenset(), False
    ids = {_specific(cid, client) for cid in sorted(found)}
    ids.discard(None)
    if not ids:
        return "generic", frozenset(), False
    if len(ids) == 1:
        return "id", frozenset(ids), False
    chosen = _prefer_specific(ids, client)
    if chosen:
        return "id", frozenset({chosen}), True
    return "ambiguous", frozenset(ids), False


def _full_name_candidates(full_name: str) -> List[str]:
    """Candidate compound names in Step 1's full name, by fixed rules:

    1. the whole full name;
    2. the text outside parentheses, and the text inside each parenthesis -- but a
       parenthesis holding a list (``(catechin, red grain pigment)``) gives no candidate;
    3. of the whole and outside texts, the head of a list only (the piece before the first
       ``", "`` / ``"; "`` / ``" and "`` / ``" or "``): ``starch`` in "NSC reserves, starch and
       soluble sugars" names one member of a pool, not the pool;
    4. a head starting with "the"/"a"/"an" is a description and is dropped; otherwise it is cut
       before the first " the "/" a "/" an ".
    """
    full_name = (full_name or "").strip()
    if not full_name:
        return []
    texts = [full_name]
    outside = _PARENTHESIS.sub("", full_name).strip()
    if outside != full_name:
        texts.append(outside)
    texts += [inside.strip() for inside in _PARENTHESIS.findall(full_name)
              if len(_LIST_SEPARATOR.split(inside.strip())) == 1]
    heads = []
    for text in texts:
        head = _LIST_SEPARATOR.split(text)[0].strip()
        if not head or _ARTICLE_START.match(head):
            continue
        head = _ARTICLE_INSIDE.split(head)[0].strip()
        if head and head != text:
            heads.append(head)
    return list(dict.fromkeys(texts + heads))


def _resolve_full_name(full_name: str, client: KeggClient) -> FrozenSet[str]:
    """Route ``full_name``: each candidate (``_full_name_candidates``) meets the hormone table,
    else the KEGG names and synonyms exactly after ``_canon``. Accepted only if every candidate
    that hits gives the same compound(s); a candidate hitting only generic entries, or several
    compounds, blocks it. Only if no candidate hits: a trailing number is dropped
    (plastoquinone-9 -> plastoquinone, PQ-9 -> PQ) where >= 3 characters remain, and the
    shortened candidates are tried the same way."""
    _, canon = _compound_tables(client)

    def hits_of(candidates):
        hits = []
        for candidate in candidates:
            table_ids = _HORMONES.get(_norm(candidate))
            if table_ids:
                hits.append(("id", table_ids))
                continue
            kind, ids, _ = _lookup_compound(_canon(candidate), canon, client)
            if kind != "nohit":
                hits.append((kind, ids))
        return hits

    candidates = _full_name_candidates(full_name)
    hits = hits_of(candidates)
    if not hits:
        shortened = [_NUMBER_SUFFIX.sub("", c) for c in candidates if _NUMBER_SUFFIX.search(c)]
        hits = hits_of([c for c in shortened if len(_norm(c)) >= 3])
    if not hits or any(kind != "id" for kind, _ in hits):
        return frozenset()
    found = {ids for _, ids in hits}
    return next(iter(found)) if len(found) == 1 else frozenset()


# Route ``kegg_class`` and ``trait_compound`` drop at most this many leading words, never the last.
MAX_DROPPED_WORDS = 2

# Broad hub classes (Amino acid, Fatty acid, Protein, Sugar): in so many reactions that a short
# KEGG path to them grounds almost any enzyme. Route ``kegg_class`` never accepts them.
BLOCKED_CLASSES: FrozenSet[str] = frozenset({"C00045", "C00162", "C00017", "C11477"})

# A compound-content trait ends in one measure word ("Glucosinolate Content"), which
# ``trait_compound`` strips before resolving the compound.
MEASURE_WORDS: Tuple[str, ...] = ("content", "concentration", "level", "levels", "accumulation",
                                  "amount", "abundance")
TRAIT_NOT_COMPOUND = "trait is not a compound amount"


def _singular(name: str) -> str:
    """Singular of the last word: ``-ies`` -> ``-y``; else a final ``s`` dropped unless the word
    ends in ``ss``/``us``/``is`` (glucosinolates -> glucosinolate, amino acids -> amino acid)."""
    words = name.split(" ")
    last = words[-1]
    if last.lower().endswith("ies"):
        last = last[:-3] + "y"
    elif last.lower().endswith("s") and not last.lower().endswith(("ss", "us", "is")):
        last = last[:-1]
    return " ".join(words[:-1] + [last])


# Words of a class name: split on spaces and underscores, and on a hyphen between two words of
# >= 2 letters ("Long-Chain"), never on a locant or stereo hyphen ("4-", "p-", "L-").
_CLASS_WORD_SPLIT = re.compile(r"[\s_]+|(?<=[A-Za-z]{2})-(?=[A-Za-z]{2})")


def _class_forms(key: str) -> List[Tuple[str, bool]]:
    """(form, a word was dropped) for route ``kegg_class``, in order: as is, singular, then
    one and two leading words dropped (``MAX_DROPPED_WORDS``), each followed by its singular.
    The last word is never dropped: a one-word key gives only itself and its singular."""
    words = [w for w in _CLASS_WORD_SPLIT.split(key.strip()) if w]
    forms = [(key, False), (_singular(key), False)]
    for n in range(1, min(MAX_DROPPED_WORDS, len(words) - 1) + 1):
        rest = " ".join(words[n:])
        forms += [(rest, True), (_singular(rest), True)]
    return list(dict.fromkeys(forms))


def _resolve_class(node: str, full_name: str, client: KeggClient,
                   species_compounds: FrozenSet[str]) -> Tuple[FrozenSet[str], bool]:
    """Route ``kegg_class``: (the one generic compound id, a leading word was dropped) or
    (empty, False). Keys: the node name, then each ``_full_name_candidates`` candidate; per key
    the forms of ``_class_forms`` (as is, singular, 1 then 2 leading words dropped). Each form meets
    both name indexes (exact ``_norm`` and ``_canon``); only generic ids (``_specific`` is None)
    used by the species and not in ``BLOCKED_CLASSES`` count. The first form meeting any
    decides: one id resolves, several leave the node unresolved."""
    exact, _ = _compounds(client)
    _, canon = _compound_tables(client)
    keys = [node.replace("_", " ").strip()] + _full_name_candidates(full_name)
    for key in keys:
        for form, dropped in _class_forms(key):
            found = exact.get(_norm(form), set()) | canon.get(_canon(form), set())
            ids = {cid for cid in found
                   if cid in species_compounds and cid not in BLOCKED_CLASSES
                   and _specific(cid, client) is None}
            if len(ids) == 1:
                return frozenset(ids), dropped
            if ids:
                return frozenset(), False
    return frozenset(), False


# ------------------------------------------------------------------ public

def _narrow(ids: FrozenSet[str], descriptions: Dict[str, str], full_name: str) -> FrozenSet[str]:
    """Unrelated genes can share a symbol (Arabidopsis PAP1: an anthocyanin MYB, a phosphatidic
    acid phosphatase, a phytochrome-associated protein). When ``full_name`` equals the KEGG
    (route ``ncbi``: NCBI) description of some of them (case, punctuation and parentheses
    ignored), only those are kept; otherwise all are (paralogues sharing a symbol all count).
    """
    wanted = _description_key(full_name)
    if len(ids) > 1 and wanted:
        same = frozenset(gid for gid in ids if descriptions.get(gid) == wanted)
        if same:
            return same
    return ids


def _lookup(keys: Set[str], org: str, client: KeggClient,
            full_name: str = "") -> Tuple[FrozenSet[str], str]:
    """(KEGG gene ids carrying any of ``keys`` as a name, route): KEGG symbols first, NCBI
    Gene names only if the KEGG symbols give nothing."""
    for via, source in (("kegg_symbol", _genes_of), ("ncbi", _ncbi_genes_of)):
        index, descriptions = source(org, client)
        ids = frozenset(gid for key in keys for gid in index.get(key, ()))
        if ids:
            return _narrow(ids, descriptions, full_name), via
    return frozenset(), ""


def _family(bases: Set[str], org: str, client: KeggClient) -> FrozenSet[str]:
    """Route ``family``: an unnumbered name N (``C4H``, ``4CL``, ``CCoAOMT``) stands for the
    numbered paralogues N + digits + optional letter (``C4H1``, ``C4H2``, ``SPL13a``). N must
    have >= 3 characters (normalised) and not end in a digit. KEGG symbols first, NCBI names
    only if those give nothing; the family is accepted only if all members share one KO
    (``_one_shared_ko``), and then every member is kept."""
    bases = {b for b in bases if len(b) >= 3 and not b[-1].isdigit()}
    if not bases:
        return frozenset()
    member = re.compile("(?:" + "|".join(re.escape(b) for b in sorted(bases)) + r")\d+[a-z]?")
    for source in (_genes_of, _ncbi_genes_of):
        index, _ = source(org, client)
        ids = frozenset(gid for key, genes in index.items() if member.fullmatch(key)
                        for gid in genes)
        if ids:
            return ids if _one_shared_ko(ids, org, client) else frozenset()
    return frozenset()


def _kos_of(org: str, client: KeggClient) -> Dict[str, Set[str]]:
    """KEGG gene id -> its KO ids, from ``link/ko/<org>`` (one cached call per organism)."""
    per_client = _ko_index.setdefault(client, {})
    if org not in per_client:
        kos: Dict[str, Set[str]] = {}
        for line in client.get(f"link/ko/{org}").splitlines():
            pair = line.strip().split("\t")
            if len(pair) == 2:
                gene, ko = (pair if pair[1].startswith("ko:") else pair[::-1])
                kos.setdefault(gene, set()).add(ko)
        per_client[org] = kos
    return per_client[org]


def _one_shared_ko(ids: FrozenSet[str], org: str, client: KeggClient) -> bool:
    """A numbered family is accepted only if every member has exactly the same single KO.

    Homonymous families are common (ACO1.. are ACC oxidases and aconitases; HY1.. mixes HY5
    and phytochromobilin synthase; CCR1.. mixes cinnamoyl-CoA reductase and CRINKLY4
    kinases); unanimity on one KO, not a majority, keeps those out. Families without KOs
    (transcription factors) stay unresolved, which costs nothing for reaction matching.
    """
    kos = _kos_of(org, client)
    member_kos = [frozenset(kos.get(gid, ())) for gid in ids]
    return all(len(k) == 1 for k in member_kos) and len(set(member_kos)) == 1


# ------------------------------------------------------------------ genes: route ko_name

# Genus + species codes of species without a KEGG genome here, seen as gene-name prefixes in
# the networks (BnaC02.gtr2, VfGPAT8, ClINV, AhLEC1b ...): such a name is another species'
# gene and never takes route ko_name. Followed by an upper-case letter or a digit.
NO_GENOME_PREFIXES = ("Bna", "Vf", "Ah", "Cl", "Hv", "Vv", "Gh", "Ph", "Pp", "Ps", "Cs", "Ib",
                      "Ga", "Fa", "Pv", "Ns", "Rc", "Jc", "Ec", "Ac", "Ma", "Le", "Ntab", "Bra",
                      "Br", "Bo", "Lj", "Pa", "Ptr", "Pt", "Eg", "Ej", "Dc", "Cm", "Cr")
_NO_GENOME_PREFIX = re.compile(
    r"^(?:" + "|".join(sorted(NO_GENOME_PREFIXES, key=len, reverse=True)) + r")(?=[A-Z0-9])")
# A full name naming a microbe marks a transgene with a bare bacterial/yeast symbol (E. coli
# otsB, Erwinia crtB): KEGG would map it to the plant's own enzymes.
_MICROBE = re.compile(r"bacteri\w*|Escherichia|E\. ?coli|Erwinia|Pantoea|Agrobacterium|"
                      r"Synechocystis|Synechococcus|Pseudomonas|Arthrobacter|Streptomyces|"
                      r"Saccharomyces|yeast|fung\w+", re.I)
_EC_NUMBER = re.compile(r"\s*\[EC:[^\]]*\]")
_SEPARATOR_SUFFIX = re.compile(r"(.*[A-Za-z0-9])[-_;.](?:\d+[A-Za-z]?|[A-Za-z])")
_NUMBER_PARALOGUE = re.compile(r"(.*[a-z])\d+[a-z]?")


def _ko_symbols(client: KeggClient) -> Tuple[Dict[str, Set[str]], Dict[str, str]]:
    """(normalised KO symbol -> KO ids, KO id -> definition without its EC numbers), from
    ``list/ko`` (one cached call): ``K13606<TAB>NOL, NYC1; chlorophyll(ide) b reductase``."""
    if client not in _ko_symbol_index:
        symbols: Dict[str, Set[str]] = {}
        definitions: Dict[str, str] = {}
        for line in client.get("list/ko").splitlines():
            ko, _, rest = line.partition("\t")
            ko = ko.strip()
            if not ko.startswith("ko:"):
                ko = "ko:" + ko
            head, sep, definition = rest.partition("; ")
            if not sep:
                continue
            definitions[ko] = _EC_NUMBER.sub("", definition).strip()
            for symbol in head.split(", "):
                key = _norm(symbol.strip())
                if key:
                    symbols.setdefault(key, set()).add(ko)
        _ko_symbol_index[client] = (symbols, definitions)
    return _ko_symbol_index[client]


def _not_this_species(node: str, full_name: str,
                      home: FrozenSet[str] = frozenset()) -> bool:
    """Is a node with no other KEGG genome's prefix still another organism's gene (prefix of a
    species without a KEGG genome, or a full name naming a microbe)? Such names never take
    ko_name. A node starting with one of the trait species' ``home`` prefixes is its own gene
    whatever ``NO_GENOME_PREFIXES`` holds (``Bna`` in a Brassica napus network). (``resolve_genes``
    calls this only when the node's own prefix, if any, is the trait species'.)"""
    prefix, _ = _split_prefix(node)
    home_prefix, _ = _split_home(node, home)
    if not prefix and not home_prefix and _NO_GENOME_PREFIX.match(node):
        return True
    return bool(_MICROBE.search(full_name or ""))


def _ko_name(node: str, full_name: str, org: str, client: KeggClient,
             split_prefix: bool = True) -> FrozenSet[str]:
    """Route ``ko_name``: the node name (and a one-word full name) against KO symbols.

    Exact keys first; only if none hits, a separator copy suffix is dropped from the raw name
    (``PHT1_4`` -> ``PHT1``, ``CAD-C`` -> ``CAD``, ``TaTPP-7A`` -> ``TPP``); only if that
    hits nothing either, a trailing paralogue number (+ <= 1 letter) from the key (``dxs1`` ->
    ``dxs``). A shortened base keeps >= 3 characters; a trailing-number base also ends in a
    letter. More than one KO:
    only those whose definition equals the full name are kept (``_description_key``); not
    exactly one left -> unresolved. The KO must hold >= 1 trait-species gene; all of them are
    the node's genes. ``split_prefix`` False: the node's species prefix is never dropped
    (a home prefix that would leave < 3 characters, ``_split_home``).
    """
    symbols, definitions = _ko_symbols(client)
    keys = set(_keys(node)) if split_prefix else {k for k in (_norm(node),) if k}
    raws = [node]
    one_word = (full_name or "").strip()
    if one_word and not re.search(r"\s", one_word):
        keys |= _keys(one_word)
        raws.append(one_word)

    kos = {ko for key in keys for ko in symbols.get(key, ())}
    if not kos:
        bases = set()
        for raw in raws:
            prefix, rest = _split_prefix(raw) if split_prefix or raw != node else (None, raw)
            for form in {raw, rest} if prefix else {raw}:
                m = _SEPARATOR_SUFFIX.fullmatch(form.strip())
                if m:
                    bases.add(_norm(m.group(1)))
        bases = {b for b in bases if len(b) >= 3}
        kos = {ko for b in bases for ko in symbols.get(b, ())}
        keys |= bases
    if not kos:
        bases = {m.group(1) for key in keys for m in [_NUMBER_PARALOGUE.fullmatch(key)]
                 if m and len(m.group(1)) >= 3}
        kos = {ko for b in bases for ko in symbols.get(b, ())}
    if len(kos) > 1:
        wanted = _description_key(full_name)
        kos = {ko for ko in kos
               if wanted and _description_key(definitions.get(ko, "")) == wanted}
    if len(kos) != 1:
        return frozenset()
    (ko,) = kos
    return frozenset(gene for gene, gene_kos in _kos_of(org, client).items() if ko in gene_kos)


def resolve_genes(node: str, full_name: str, org: str, client: KeggClient,
                  species: str = "") -> GeneHit:
    """KEGG gene ids of a gene node, by exact symbol only (see module docstring).

    ``full_name`` (Step 1's ``fn``) is used only when it is itself a symbol (no spaces).
    ``species`` (the trait species' name): a node starting with one of its ``home_prefixes``
    is the trait species' own gene (looked up with and without the prefix), never foreign and
    never "no genome". A home prefix that would leave < 3 characters splits nothing ("CaM1"
    in Capsicum annuum stays CaM1, even though ``Ca`` is in the fixed table). Without
    ``species``, only the fixed ``SPECIES_PREFIX`` table splits prefixes.
    """
    home = home_prefixes(species, org) if species else frozenset()
    home_prefix, home_rest = _split_home(node, home)
    keys = _keys(node)
    split = True
    if home_prefix:
        prefix, rest, home_org = home_prefix, home_rest, org
        keys = keys | {k for k in (_norm(home_rest),) if k}
    elif home and _split_prefix(node)[0] in home:   # own prefix, too little left: no split
        prefix, rest, home_org, split = None, node, org, False
        keys = {k for k in (_norm(node),) if k}
    else:
        prefix, rest = _split_prefix(node)
        home_org = SPECIES_PREFIX.get(prefix) if prefix else org

    if home_org == org:
        ids, via = _lookup(keys, org, client, full_name)
    else:
        # Named after another species: the full name may still be a symbol of this one
        # (e.g. a word that only looks prefixed); otherwise use the named species' genome.
        ids, via = _lookup({_norm(node)}, org, client, full_name)
        if not ids and home_org:
            ids, via = _lookup({_norm(rest)}, home_org, client, full_name)
            if ids:
                return GeneHit(ids=ids, org=home_org, foreign=True, reason="", via=via)

    if not ids and full_name and not re.search(r"\s", full_name.strip()):
        ids, via = _lookup(_keys(full_name.strip()), org, client, full_name)

    if not ids:   # route family, only after every exact lookup found nothing
        if home_org == org:
            ids = _family(keys, org, client)
        elif home_org:
            ids = _family({_norm(rest)}, home_org, client)
            if ids:
                return GeneHit(ids=ids, org=home_org, foreign=True, reason="", via="family")
        via = "family" if ids else ""

    if not ids and home_org == org and not _not_this_species(node, full_name, home):
        # route ko_name, last of all; a home prefix is dropped first (EgTPS1 -> TPS1)
        ids = _ko_name(rest if home_prefix else node, full_name, org, client, split)
        via = "ko_name" if ids else ""

    return GeneHit(ids=ids, org=org, foreign=False, reason="" if ids else GENE_NOT_RESOLVED,
                   via=via)


def resolve_compound(node: str, node_type: str, client: KeggClient, full_name: str = "",
                     species_compounds: Optional[FrozenSet[str]] = None) -> CompoundHit:
    """KEGG compound id(s) of a metabolite or hormone node (see module docstring).

    Hormone-class spellings and chlorophyll resolve through ``hormones.json`` whatever
    ``node_type`` says (a hormone class can be typed M); other names go to the KEGG names.
    Only if the node name finds nothing: route ``specific_form`` on the node name, then route
    ``full_name`` on ``full_name`` (Step 1's ``fn``). Only if those find nothing, the node is
    not hormone-typed and ``species_compounds`` (compounds the species' reactions use) is given:
    route ``kegg_class`` (``_resolve_class``).
    """
    table_ids = _HORMONES.get(_norm(node))
    if table_ids:
        return CompoundHit(ids=table_ids, via="hormone_table", reason="")

    exact, stripped = _compounds(client)
    candidates = exact.get(_norm(node))
    if not candidates:
        candidates = stripped.get(_norm(_strip_descriptors(node.replace("_", " "))))
    if candidates:
        ids = {_specific(cid, client) for cid in sorted(candidates)}
        ids.discard(None)
        if len(ids) == 1:
            return CompoundHit(ids=frozenset(ids), via="name", reason="")

    kind, ids, took_specific = _lookup_compound(_norm(node), exact, client)
    if kind == "id" and took_specific:
        return CompoundHit(ids=ids, via="specific_form", reason="")
    ids = _resolve_full_name(full_name, client)
    if ids:
        return CompoundHit(ids=ids, via="full_name", reason="")
    if node_type != "H" and species_compounds is not None:
        ids, dropped = _resolve_class(node, full_name, client, species_compounds)
        if ids:
            return CompoundHit(ids=ids, via="kegg_class", reason="", qualifier_dropped=dropped)
    return CompoundHit(ids=frozenset(), via="name", reason=COMPOUND_NOT_RESOLVED)


def trait_compound_words(phenotype: str) -> Optional[str]:
    """The compound part of a compound-content trait's wording, or None when the wording is not
    a compound amount. Underscores read as spaces; a trailing "in <anything>" clause is dropped
    ("Lignin Content in Poplar"); then one trailing ``MEASURE_WORDS`` word is required and
    removed. Leading words (organ, qualifier) are kept: ``trait_compound`` drops them only when
    the whole rest resolves to nothing."""
    words = phenotype.replace("_", " ").split()
    for i, word in enumerate(words[1:], start=1):
        if word.casefold() == "in":
            words = words[:i]
            break
    if len(words) < 2 or words[-1].casefold() not in MEASURE_WORDS:
        return None
    return " ".join(words[:-1])


def trait_compound(phenotype: str, client: KeggClient,
                   species_compounds: Optional[FrozenSet[str]] = None) -> CompoundHit:
    """The compound a compound-content trait measures ("Aliphatic Glucosinolate Content", a
    node id such as "Seed_Feruloyl-CoA_Content", or "Lignin Content in Poplar"). The wording
    must name a compound amount (``trait_compound_words``; else unresolved, reason "trait is not
    a compound amount"). The rest goes to the name routes of ``resolve_compound`` (class route
    off), then with one, then two leading words dropped (split on spaces only, so
    "Feruloyl-CoA" stays whole here; never the last word): a specific compound always wins.
    A word dropped here is never tagged ``qualifier_dropped``. Only if all of those find
    nothing and ``species_compounds`` is given, the class route (``_resolve_class``) runs once
    on the whole rest; its own drops are then the only ones (at most two words in total) and
    are tagged ``qualifier_dropped``."""
    rest = trait_compound_words(phenotype)
    if rest is None:
        return CompoundHit(ids=frozenset(), via="name", reason=TRAIT_NOT_COMPOUND)
    words = rest.split()
    first = resolve_compound(rest, "M", client, "", None)
    if first.ids:
        return first
    for n in range(1, min(MAX_DROPPED_WORDS, len(words) - 1) + 1):
        hit = resolve_compound(" ".join(words[n:]), "M", client, "", None)
        if hit.ids:
            return hit
    if species_compounds is not None:
        ids, dropped = _resolve_class(rest, "", client, species_compounds)
        if ids:
            return CompoundHit(ids=ids, via="kegg_class", reason="", qualifier_dropped=dropped)
    return first
