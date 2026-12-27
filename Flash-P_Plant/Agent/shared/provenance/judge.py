"""
Evidence reader — compare what the reader extracted with the claim (spec 2026-10-09 §6).

The reader (``Agent/EVIDENCE_READER_AGENT.md``, Haiku) records what the sentence
says without seeing the claim's sign or direction; these rules decide the status. They are
the whole rule set: a new exception belongs in the reader's instructions, not here.
"""

from __future__ import annotations

import re
import unicodedata
from typing import List, Optional, Tuple

SUPPORTED, PARTIAL, CONTRADICTED, UNSUPPORTED = "supported", "partial", "contradicted", "unsupported"
NO_QUOTE, QUOTE_ABSENT, QUOTE_UNVERIFIABLE = "no_quote", "quote_absent", "quote_unverifiable"
PAPER_NOT_FOUND, NOT_READ = "paper_not_found", "not_read"
JUDGEMENTS = (SUPPORTED, PARTIAL, CONTRADICTED, UNSUPPORTED, NO_QUOTE, QUOTE_ABSENT,
              QUOTE_UNVERIFIABLE, PAPER_NOT_FOUND, NOT_READ)
GROUNDED = frozenset({SUPPORTED, PARTIAL})

PERTURBATIONS = ("loss", "gain", "treatment", "combination", "natural_variant", "none")
TRAIT_MATCHES = ("same", "inverse", "related", "different")
DIRECTIONS = ("up", "down", "unchanged")
EFFECTS = ("activates", "represses", "binds", "associated", "none")
ORIENTATIONS = ("as_given", "reversed", "unclear")
IDENTITY_MATCHES = ("exact", "ambiguous", "different")
EVIDENCE_BASES = ("experimental", "stated_mechanism", "hypothesis", "association", "unclear")
COMPARISON_MATCHES = ("matched", "different", "unclear")

_TEST_KEYS = ("found", "perturbation", "trait", "trait_match", "comparisons", "species",
              "own_result", "note")
_EDGE_KEYS = ("found", "effect", "orientation", "species", "own_result", "note")
# An edge into the trait is also read the way a test is (2026-10-13): given only `effect`, readers
# took "FT1 RNAi gave late flowering" as FT1 activates flowering, the opposite of
# FT1 -| Days_To_Heading (22 of 43 such edges contradicted over the wheat heading-date runs).
_TRAIT_EDGE_KEYS = ("perturbation", "trait", "trait_match", "direction")
TRAIT_EDGE_DIRECTIONS = DIRECTIONS + ("none",)

# perturbation_type, short and long forms (LEXICON.md -> perturbation_type)
_LOSS = {"ko", "kd", "lof", "dko", "tko", "qko", "dm", "knockout", "knockdown",
         "loss_of_function", "double_knockout", "triple_knockout", "double_mutant", "mutant"}
_GAIN = {"oe", "gof", "overexpression", "gain_of_function"}
_TREAT = {"trt", "treatment"}
_COMBO = {"rsc", "cmb", "ep", "rescue", "combined", "epistasis"}

_ED = {"up": "up", "increased": "up", "dn": "down", "down": "down", "decreased": "down",
       "nc": "unchanged", "unchanged": "unchanged"}
_FLIP = {"up": "down", "down": "up", "unchanged": "unchanged"}


def test_names(label: str) -> List[str]:
    """The names a test's label gives the reader: one per ``+`` part, suffixes kept."""
    parts = [p.strip() for p in str(label or "").split("+") if p.strip()]
    return parts or [str(label or "")]


def claim_class(pt: str, label: str) -> str:
    """loss | gain | treatment | combination | unknown, from ``pt`` (and ``+`` in the label)."""
    if "+" in str(label or ""):
        return "combination"
    key = str(pt or "").strip().lower()
    for cls, codes in (("loss", _LOSS), ("gain", _GAIN), ("treatment", _TREAT),
                       ("combination", _COMBO)):
        if key in codes:
            return cls
    return "unknown"


def into_trait(item: dict) -> bool:
    """True for an edge item whose target is the phenotype node."""
    names = list(item.get("names") or [])
    return (item.get("kind") == "edge" and len(names) == 2
            and names[1] == (item.get("phenotype") or {}).get("name"))


def validate(item: dict, out: Optional[dict]) -> List[str]:
    """Problems with one reader output for ``item``; empty when usable."""
    if not isinstance(out, dict):
        return ["no output"]
    kind = item.get("kind")
    keys = (_TEST_KEYS if kind == "test"
            else _EDGE_KEYS + _TRAIT_EDGE_KEYS if into_trait(item) else _EDGE_KEYS)
    probs = [f"missing key {k!r}" for k in keys if k not in out]
    if probs:
        return probs
    found = out.get("found")
    if not isinstance(found, dict):
        return ["found is not an object"]
    names = list(item.get("names") or [])
    for n in names:
        if n not in found:
            probs.append(f"found has no entry for {n!r}")
    extra = sorted(set(found) - set(names))
    if extra:
        probs.append(f"found has unexpected keys {extra}")
    for n, v in found.items():
        if v is not None and not isinstance(v, str):
            probs.append(f"found[{n!r}] is neither a phrase nor null")
    if item.get("reader_protocol") == 2:
        if out.get("identity_match") not in IDENTITY_MATCHES:
            probs.append("identity_match must describe the named entities' actual identity")
        if out.get("evidence_basis") not in EVIDENCE_BASES:
            probs.append("evidence_basis must describe the reported result")
        if kind == "test":
            for c in out.get("comparisons", []) if isinstance(out.get("comparisons"), list) else []:
                if isinstance(c, dict) and c.get("match") not in COMPARISON_MATCHES:
                    probs.append("each comparison requires a match decision")
    if not isinstance(out.get("own_result"), bool):
        probs.append("own_result is not true/false")
    if kind == "test":
        if out.get("perturbation") not in PERTURBATIONS:
            probs.append(f"perturbation {out.get('perturbation')!r} not in {PERTURBATIONS}")
        if out.get("trait_match") not in TRAIT_MATCHES:
            probs.append(f"trait_match {out.get('trait_match')!r} not in {TRAIT_MATCHES}")
        comps = out.get("comparisons")
        if not isinstance(comps, list) or len(comps) > 3:
            probs.append("comparisons must be a list of at most 3")
        else:
            for c in comps:
                if not isinstance(c, dict) or c.get("direction") not in DIRECTIONS:
                    probs.append(f"comparison {c!r} has no direction in {DIRECTIONS}")
    else:
        if out.get("effect") not in EFFECTS:
            probs.append(f"effect {out.get('effect')!r} not in {EFFECTS}")
        if out.get("orientation") not in ORIENTATIONS:
            probs.append(f"orientation {out.get('orientation')!r} not in {ORIENTATIONS}")
        if into_trait(item):
            if out.get("perturbation") not in PERTURBATIONS:
                probs.append(f"perturbation {out.get('perturbation')!r} not in {PERTURBATIONS}")
            if out.get("trait_match") not in TRAIT_MATCHES:
                probs.append(f"trait_match {out.get('trait_match')!r} not in {TRAIT_MATCHES}")
            if out.get("direction") not in TRAIT_EDGE_DIRECTIONS:
                probs.append(f"direction {out.get('direction')!r} not in {TRAIT_EDGE_DIRECTIONS}")
    return probs


# Row flag (evidence.json) for a name check_found cleared: the reader's words for it are not
# in the passage.
FOUND_NOT_IN_TEXT = "found_not_in_text"

# Words that say how a gene was perturbed or what was measured, not which gene or compound:
# a reader may add them ("RCAL knockout" for "RCAL knockdown and knockout plants").
_GENERIC = frozenset("""
a an and as at by for from in of on or the to with
allele alleles background construct constructs double expression function gain gene genes
knockdown knockout knockouts ko kd line lines loss lof gof mutant mutants mutation mutations
null oe overexpressed overexpressing overexpression plant plants protein proteins rnai single
silenced silencing transgene transgenic treated treatment triple type wild
""".split())
# An HTML tag starts with its name (<i>, </sub>), so "P < 0.01 ... (>125 d)" is not one.
_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?>")
_WORD = re.compile(r"[^\W_]+")
_PREFIX = re.compile(r"^[a-z]{1,3}(?=[a-z]*\d)")   # a species prefix: Os in OsSRS3, Ta in TaGW2


def _words(text: str, tag: str = "") -> List[str]:
    text = unicodedata.normalize("NFKC", _TAG.sub(tag, str(text or ""))).casefold()
    return _WORD.findall(text)


def words_absent(value: str, text: str) -> List[str]:
    """The naming words of ``value`` (all but the generic words in ``_GENERIC``) that ``text``
    does not contain, ignoring markup, case, punctuation and spacing. A word of three or more
    characters also counts when it is part of a longer word (DEP1 in OsDEP1, day in days) or
    once a species prefix is dropped (OsSRS3 for srs3). Empty as well when the whole value,
    spaces and punctuation removed, is in the text (panicle 1 for panicle1)."""
    # Markup is read both ways: TiO<sub>2</sub> is TiO2, d3<sup>s2-215</sup> is d3 s2-215.
    words = _words(text) + _words(text, " ")
    have, joined = set(words), "".join(_words(text))
    whole = "".join(_words(value))
    if len(whole) >= 4 and whole in joined:
        return []

    def present(w: str) -> bool:
        if w in have or (len(w) >= 3 and w in joined):
            return True
        bare = _PREFIX.sub("", w)
        return bare != w and len(bare) >= 3 and bare in joined

    return [w for w in _words(value) if w not in _GENERIC and not present(w)]


def check_found(item: dict, out: dict, phenotype: str) -> Tuple[dict, List[str]]:
    """``out`` with a ``found`` value set to null when the item's context and title contain
    neither its naming words nor those of the name itself (or the full name the item gives for
    it), and the names so cleared. A value the reader condensed or abbreviated from the text
    passes; a name it supplied from memory ("isopentenyl diphosphate" for IPP, in a sentence
    about terpenoid precursors) does not. The trait entry (``phenotype``) is left alone: the
    reader describes the trait in its own words and ``trait_match`` judges it."""
    text = f"{item.get('context', '')} {item.get('title', '')}".replace("[[", " ").replace("]]", " ")
    full = item.get("full_names") or {}
    found = dict(out.get("found") or {})

    def unsupported(n: str, v) -> bool:
        if n == phenotype or not isinstance(v, str) or not v.strip():
            return False
        return all(words_absent(c, text) for c in (v, n.replace("_", " "), full.get(n, "")) if c)

    cleared = [n for n, v in found.items() if unsupported(n, v)]
    for n in cleared:
        found[n] = None
    return ({**out, "found": found} if cleared else out), cleared


def judge_test(rec: dict, phenotype: str, out: dict) -> Tuple[str, str, List[str]]:
    """(judgement, reason, flags) for a perturbation test; first matching rule wins."""
    flags: List[str] = []
    found = out["found"]
    missing = [n for n in test_names(rec.get("g", "")) + [phenotype] if not found.get(n)]
    if missing:
        return UNSUPPORTED, f"not named in the text: {', '.join(missing)}", flags
    strict = out.get("identity_match") in IDENTITY_MATCHES
    cc, rc = claim_class(rec.get("pt", ""), rec.get("g", "")), out["perturbation"]
    if strict:
        if out["identity_match"] != "exact":
            return UNSUPPORTED, "the experimental entities or collective genotype are not established", ["identity_mismatch"]
        if out.get("evidence_basis") != "experimental":
            return UNSUPPORTED, "the text does not state an experimental phenotype result", ["nonexperimental"]
        if species_flag(rec.get("sp", ""), out.get("species", "")):
            return UNSUPPORTED, "the reported organism differs from the recorded experiment", ["species_mismatch"]
        if out["trait_match"] == "related":
            return UNSUPPORTED, f"the text measures a related process or proxy ({out['trait']})", ["related_trait"]
        if cc != "unknown" and cc != rc and {cc, rc} != {"loss", "gain"}:
            return UNSUPPORTED, f"the text describes {rc}; the encoded intervention is {cc}", ["perturbation_mismatch"]
    if {cc, rc} == {"loss", "gain"}:
        # the opposite-class warning encoding_checklist.py reads from evidence.json
        return UNSUPPORTED, f"the text describes {rc} of function, the claim {cc}", ["opposite_class_cue"]
    if out["trait_match"] == "different":
        return UNSUPPORTED, f"the text measures a different trait ({out['trait']})", flags
    comparisons = out["comparisons"]
    if strict:
        comparisons = [c for c in comparisons if c.get("match") == "matched"]
        if not comparisons:
            return UNSUPPORTED, "no matching experimental comparison was established", ["comparison_mismatch"]
        if len({c["direction"] for c in comparisons}) > 1:
            return UNSUPPORTED, "matching comparisons give different directions; comparator must be resolved", ["comparison_ambiguous"]
    dirs = [c["direction"] for c in comparisons]
    if not dirs:
        return UNSUPPORTED, "the text states no direction", flags
    claimed = _ED.get(str(rec.get("ed", "")).strip().lower())
    if claimed is None:
        return UNSUPPORTED, f"the claim has no direction ({rec.get('ed')!r})", flags
    if out["trait_match"] == "inverse":
        dirs = [_FLIP[d] for d in dirs]
    if rec.get("inv") and out["trait_match"] == "same":
        flags.append("inverse_disagreement")
    if claimed not in dirs:
        return CONTRADICTED, f"the text reports {', '.join(dirs)}; the claim {claimed}", flags
    reasons = []
    if out["trait_match"] == "related":
        reasons.append(f"related trait ({out['trait']})")
    if not out["own_result"]:
        reasons.append("cited from other work")
    if rc == "natural_variant" and cc in ("loss", "gain"):
        reasons.append("natural variant, not an engineered perturbation")
    if rc == "none" and cc in ("loss", "gain"):
        reasons.append("no engineered perturbation reported (a correlation)")
    if reasons:
        return PARTIAL, "; ".join(reasons), flags
    return SUPPORTED, "", flags


def judge_edge(rec: dict, out: dict, phenotype: str = "") -> Tuple[str, str, List[str]]:
    """(judgement, reason, flags) for an edge source -> target with sign ``x``.

    An edge into ``phenotype`` whose record states a direction is judged on that direction
    (``_judge_trait_edge``); otherwise on ``effect``.
    """
    found = out["found"]
    missing = [n for n in (rec["s"], rec["t"]) if not found.get(n)]
    if missing:
        return UNSUPPORTED, f"not named in the text: {', '.join(missing)}", []
    strict = out.get("identity_match") in IDENTITY_MATCHES
    if strict:
        if out["identity_match"] != "exact":
            return UNSUPPORTED, "the named endpoints are not the exact entities in the passage", ["identity_mismatch"]
        if out.get("evidence_basis") not in ("experimental", "stated_mechanism"):
            return UNSUPPORTED, "no experimentally supported or explicitly stated directed mechanism", ["unsigned_mechanism"]
        if out["orientation"] != "as_given":
            return UNSUPPORTED, "the direction of influence between these exact endpoints is unclear or reversed", ["orientation_mismatch"]
        if out["effect"] in ("binds", "associated", "none") and not (phenotype and rec["t"] == phenotype and out.get("direction") in DIRECTIONS):
            return UNSUPPORTED, "no signed effect between the endpoints is stated", ["unsigned_mechanism"]
    if out["orientation"] == "reversed":
        return UNSUPPORTED, "the text has the target acting on the source", []
    if phenotype and rec["t"] == phenotype and out.get("direction") in DIRECTIONS:
        return _judge_trait_edge(rec, out)
    if out["effect"] == "none":
        return UNSUPPORTED, "the text states no effect of the source on the target", []
    sign = {"activates": 1, "represses": -1}.get(out["effect"])
    if sign is not None and sign != int(rec["x"]):
        return CONTRADICTED, f"the text says the source {out['effect']} the target", []
    reasons = []
    if sign is None:
        reasons.append(f"no sign stated ({out['effect']})")
    if not out["own_result"]:
        reasons.append("cited from other work")
    if reasons:
        return PARTIAL, "; ".join(reasons), []
    return SUPPORTED, "", []


def _judge_trait_edge(rec: dict, out: dict) -> Tuple[str, str, List[str]]:
    """An edge into the trait: the sign is the trait's direction, reversed for an inverse
    measure and for a loss of the source; the reader never reverses it itself."""
    if out["trait_match"] == "different":
        return UNSUPPORTED, f"the text measures a different trait ({out['trait']})", []
    if out.get("identity_match") in IDENTITY_MATCHES and out["trait_match"] == "related":
        return UNSUPPORTED, f"the text measures a related process or proxy ({out['trait']})", ["related_trait"]
    d = out["direction"]
    if d == "unchanged":
        return UNSUPPORTED, "the text reports no change in the trait", []
    if out["trait_match"] == "inverse":
        d = _FLIP[d]
    pert = out["perturbation"]
    if pert in ("combination", "natural_variant"):
        why = ("a combined perturbation" if pert == "combination"
               else "a natural variant, not said to raise or remove the source")
        if out.get("identity_match") in IDENTITY_MATCHES:
            return UNSUPPORTED, f"no sign for the source alone ({why})", ["unsigned_mechanism"]
        return PARTIAL, f"no sign for the source alone ({why})", []
    sign = (1 if d == "up" else -1) * (-1 if pert == "loss" else 1)
    if sign != int(rec["x"]):
        how = {"loss": "with a loss of the source", "gain": "with a gain of the source",
               "treatment": "with the treatment", "none": "with the source present"}[pert]
        return CONTRADICTED, f"the text reports the trait {d} {how}", []
    reasons = []
    if out["trait_match"] == "related":
        reasons.append(f"related trait ({out['trait']})")
    if not out["own_result"]:
        reasons.append("cited from other work")
    if reasons:
        return PARTIAL, "; ".join(reasons), []
    return SUPPORTED, "", []


def species_flag(curated: str, read: str) -> List[str]:
    """Mismatch when reported binomials identify different organisms."""
    a = str(curated or "").split()
    b = str(read or "").split()
    if a and b and a[0].lower() != b[0].lower():
        return ["species_mismatch"]
    if len(a) >= 2 and len(b) >= 2 and a[1].lower() not in {"sp.", "spp.", "sp"} and b[1].lower() not in {"sp.", "spp.", "sp"} and a[1].lower() != b[1].lower():
        if a[1].islower() and b[1].islower():
            return ["species_mismatch"]
    return []
