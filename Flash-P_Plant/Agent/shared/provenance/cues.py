"""
Perturbation-type cues in paper text — the opposite-class warning (spec D3).

A perturbation test says "knocking out X raised the phenotype". If the only
perturbation language near X in the cited paper is of the *other* class — the paper
overexpresses X, and nobody knocks it out — the test probably describes an experiment
the paper did not do. That is worth a flag. It is not worth a veto: the cue spike
(``analysis/cue_spike/``) scored cue matching against the blinded label audit, and as a
gate it barely beat plain co-mention, while "only the opposite class is present"
flagged 17 tests of which 14 were unsupported.

The LOF/GOF expressions and ``lof_by_case`` are copied from
``analysis/cue_spike/cue_spike.py`` so the flag means exactly what the spike measured.
Only tests whose perturbation type is loss- or gain-of-function are judged; treatments,
rescues and combined perturbations are never flagged.

Free and deterministic: regular expressions over text the verifier already holds.
"""

from __future__ import annotations

import re
from typing import Iterable, List

try:
    from .ground import split_sentences
except ImportError:                                   # run directly as a script
    from ground import split_sentences

__all__ = ["OPPOSITE_CLASS_FLAG", "CUES", "perturbation_class", "lof_by_case",
           "has_cue", "opposite_class_only"]

OPPOSITE_CLASS_FLAG = "opposite_class_cue"

CUES = {
    "LOF": re.compile(
        r"\bmutant|\bmutation|knock[- ]?out|\bko\b|knock[- ]?down|\bnull\b|t-dna|crispr|cas9|\brnai\b|silenc|antisense|"
        r"amirna|artificial micro|\bvigs\b|loss[- ]of[- ]function|deficien|lacking|disrupt|defective|\bedited\b|"
        r"down-?regulat|suppress(ed|ion) (of|lines)|insertion", re.I),
    "GOF": re.compile(
        r"over-?express|\boe\b|\b35s\b|ectopic|constitutive|transgenic|gain[- ]of[- ]function|activation[- ]tag|"
        r"up-?regulat|elevated expression|overproduc|dominant", re.I),
}
OPPOSITE = {"LOF": "GOF", "GOF": "LOF"}

_LOF_CODES = {"ko", "kd", "dko", "tko", "lof", "dm"}
_GOF_CODES = {"oe", "gof"}


def perturbation_class(pt: str) -> str:
    """``"LOF"``, ``"GOF"`` or ``""`` for a perturbation type, short or long form.

    Same keyword rules as the spike's ``classes_for`` for its two genetic classes.
    """
    p = str(pt or "").strip().lower()
    if p in _LOF_CODES:
        return "LOF"
    if p in _GOF_CODES:
        return "GOF"
    if any(k in p for k in ("knockout", "knockdown", "loss", "mutant", "double", "triple")):
        return "LOF"
    if "overexpression" in p or "gain" in p:
        return "GOF"
    return ""


def lof_by_case(sent: str, aliases: Iterable[str]) -> bool:
    """Arabidopsis-style convention: a lower-case symbol (``max2``, ``d14-1``) is the mutant."""
    for a in aliases:
        if re.fullmatch(r"[A-Z][A-Z0-9]{1,9}", a) and re.search(rf"\b{a.lower()}(-\d+)?\b", sent):
            return True
    return False


def has_cue(text: str, cls: str, aliases: Iterable[str]) -> bool:
    if cls == "LOF" and lof_by_case(text, aliases):
        return True
    return bool(CUES[cls].search(text))


def opposite_class_only(pt: str, gene_aliases: Iterable[str], text: str) -> bool:
    """True when every perturbation cue near the gene is of the opposite class.

    "Near" is the sentence that mentions the gene plus one sentence either side. The
    flag is raised only if no window carries a cue of the test's own class *and* at
    least one window carries a cue of the opposite class.
    """
    cls = perturbation_class(pt)
    if not cls or not text:
        return False
    aliases: List[str] = sorted({a for a in gene_aliases if a and len(a) >= 2},
                                key=len, reverse=True)
    if not aliases:
        return False
    gene = re.compile(r"\b(" + "|".join(re.escape(a) for a in aliases) + r")", re.I)
    sents = split_sentences(re.sub(r"<[^>]+>", "", text))
    opposite = False
    for i, sent in enumerate(sents):
        if not gene.search(sent):
            continue
        window = " ".join(sents[max(0, i - 1): i + 2])
        if has_cue(window, cls, aliases):
            return False                       # the test's own class is present
        if has_cue(window, OPPOSITE[cls], aliases):
            opposite = True
    return opposite


if __name__ == "__main__":
    ok = True
    oe_only = "PsBRC1 overexpression lines in Arabidopsis showed fewer branches."
    ok &= opposite_class_only("knockout", {"PsBRC1", "BRC1"}, oe_only)
    ok &= not opposite_class_only("overexpression", {"PsBRC1", "BRC1"}, oe_only)
    ok &= not opposite_class_only("knockout", {"BRC1"}, "brc1 plants branched more. 35S:BRC1 did not.")
    ok &= not opposite_class_only("treatment", {"BRC1"}, oe_only)
    print("cues self-test:", "OK" if ok else "FAILED")
