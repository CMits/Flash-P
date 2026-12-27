#!/usr/bin/env python3
"""
Encoding checklist — mechanical warning flags on the reconciled tests (Step 3).

USAGE:
    python Agent/shared/encoding_checklist.py <NET>
    python Agent/shared/encoding_checklist.py <NET> --iteration N

Reads the reconciled tests of the baseline (data/reconciled_perturbation_dataset.json)
or, with --iteration N, of refinement/iteration_N/ (its tests snapshot), plus
data/evidence.json and data/perturbation_dataset.json when they exist. Adds flags to
each test's ``fl`` and writes the tests file back in place (light_io.dump_slim).

Flags (PIPELINE_REFERENCE.md -> Encoding flags):
    opposite_class      Step 1.6 found only an opposite-class perturbation cue
                        (evidence.json row flag ``opposite_class_cue``)
    twin:<id>           same DOI and network genes, opposite perturbation class
                        (all modifiers < 1 vs all > 1) and opposite direction
    duplicate_of:<id>   same m, exo, cb, bm and ed as a lower-ID test; the
                        validators score it once (they skip the duplicate)
    n_papers:<k>        on the kept (lowest-ID) test of such a group: the group
                        cites k >= 2 distinct DOIs (replication stays visible)
    baseline_suspect    a treatment (exo) on a mutant (some m != 1) written cb: WT
    self_baseline       the test's baseline, as the validators build it, is its own perturbed
                        state (validation_common.self_baseline): "no change" under any network,
                        so the validators do not score it; re-encode it (PIPELINE_REFERENCE.md ->
                        Comparison baselines)
    inv                 Step 1 reversed ed because the paper reports the inverse measure
    condition_unencoded a combined, rescue or treatment test whose g names a part
                        (gene, treatment or condition) that m and exo do not encode:
                        a part that names a network node missing from m and exo, or
                        fewer encoded nodes than parts with a part matching none of them
    reference_line      a multi-gene test (two or more changed nodes that are not ENVIRONMENT
                        nodes) compared with wild type or a condition (cb WT or condition)
                        whose comparison names a mutant or line: pt is epistasis, or the Step
                        1.6 reader's comparisons name something other than wild type or a
                        control (a line named with its background counts), or, when the reader
                        recorded no comparison, its sentence (evidence quote, qt) or g compares it
                        with one of its own genes ("than det1-1", "abolished ... of det1-1",
                        "similar to that of siz1-2"); Step 3 re-encodes it (cb: epistasis,
                        the line in bm, ed against that line) or keeps wild type and adds the
                        agent flag reference_checked, which stops the flag; a duplicate_of
                        test is not flagged (Step 3 resolves it with the test it duplicates)
    shape_wording       a composite trait (Step 1 metadata phenotype_components) and a
                        cited sentence that describes the organ's shape (slender, round,
                        oval or pear-shaped; a shape index; dimensions moving in opposite
                        directions) and says nothing of the whole (size, weight, volume,
                        small, large, heavy): Step 1 should have taken no direction from it
    environment_zero    an ENVIRONMENT node at 0 in m or bm (a condition's absence written as 0):
                        the validators simulate 0 as 0.01, a hundredfold drop that inflates every
                        size the model reports for that condition; Step 3 re-encodes it at 0.5
                        (0.25 when the tests also put that node at 0.5 for a partial reduction)

The script owns only these flags: it removes and recomputes them on every run, so
running it twice gives the same file. Every other flag (the agent's, e.g.
polarity_suspect, paralog_suspect, reference_checked) is kept, in order. It never adds, removes,
renumbers or re-encodes a test, and changes no field but ``fl``.

Exit status: 0 on success; 1 if the tests file is missing or unreadable; 2 on a
usage error.
"""
from __future__ import annotations

import argparse
import copy
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
import light_io
from provenance.cues import OPPOSITE_CLASS_FLAG
from provenance.litapi import bare_doi
from validation_common import (encoding_key, id_order, load_perturbations, normalise_comparison_baseline,
                               self_baseline)

# Flags this script owns. A name ending in ":" is a prefix (it carries a test id);
# the others are matched exactly, so an agent flag that merely starts with the same
# letters (e.g. "inverse_note") is not taken for one of ours.
SCRIPT_FLAGS = ("opposite_class", "twin:", "duplicate_of:", "n_papers:", "baseline_suspect", "self_baseline", "inv",
                "condition_unencoded", "reference_line", "shape_wording", "environment_zero")
# Step 1.6's spelling of opposite_class (LEXICON's old fl example); also ours.
LEGACY_SCRIPT_FLAGS = (OPPOSITE_CLASS_FLAG,)
FLAG_TYPES = ("opposite_class", "twin", "duplicate_of", "n_papers", "baseline_suspect", "self_baseline", "inv",
              "condition_unencoded", "reference_line", "shape_wording", "environment_zero")
# Step 3's decision that a reference_line test is rightly compared with wild type; it stops the flag.
REFERENCE_CHECKED = "reference_checked"

# Perturbation types whose g joins a genetic background and a treatment or condition
# with " + " (LITERATURE_REVIEW_AGENT.md -> Test sourcing); short and long forms.
CONDITION_TYPES = {"cmb", "combined", "rsc", "rescue", "trt", "treatment"}
# Words in a g part that describe the perturbation, not the entity.
_PERT_WORDS = re.compile(r"\b(oe|ko|kd|lof|gof|mutants?|mutation|overexpression|knockout|"
                         r"knockdown|rnai|null|allele|lines?|treatment|applied|exogenous)\b")
# A sentence describing an organ's shape rather than its size, in any organ (grain, fruit,
# leaf, tuber): shape words, a shape index or ratio of two dimensions, or two dimensions moving
# in opposite directions within one sentence.
_DIM = r"(?:length|width|diameter|thickness|breadth)"
_LONG = r"(?:longer|elongated|increased length|greater length)"
_SHORT = r"(?:shorter|reduced length|decreased length)"
_WIDE = (r"(?:wider|broader|thicker|increased (?:width|diameter|thickness)|"
         r"(?:larger|greater) (?:width|diameter))")
_NARROW = (r"(?:narrower|thinner|reduced (?:width|diameter|thickness)|"
           r"decreased (?:width|diameter|thickness)|smaller (?:width|diameter))")
SHAPE_WORDING = re.compile(
    r"\bslend(?:er|erness)\b|\bround(?:er|ish|ness)?\b|\b(?:oval|ovate|obovate|oblate|"
    r"elliptical|pear[- ]shaped|flattened)\b|\bshape index\b|\bL\s*/\s*W\b|\baspect ratio\b"
    rf"|\b{_DIM}[\s-]*(?:to|/)[\s-]*{_DIM}\b"
    rf"|\b{_LONG}\b[^.;]*\b{_NARROW}\b|\b{_NARROW}\b[^.;]*\b{_LONG}\b"
    rf"|\b{_SHORT}\b[^.;]*\b{_WIDE}\b|\b{_WIDE}\b[^.;]*\b{_SHORT}\b", re.IGNORECASE)

# Words for the whole: a sentence with one of these gives a size direction whatever its shape
# words say ("wide, thick, short and heavy grains"; "small and round grain"). "smaller" or
# "larger" naming one dimension ("a smaller diameter") is not the whole. The abbreviations are
# the usual seed-weight measures (thousand-grain or hundred-seed weight).
WHOLE_WORDING = re.compile(
    r"\b(?:size|weight|weigh|heav(?:y|ier)|light(?:er)?|enlarged?|volume|area|"
    rf"(?:small(?:er)?|large(?:r)?|big(?:ger)?)(?!\s+{_DIM})|"
    r"TGW|TKW|HSW|1,?000-grain|100-seed|thousand[- ](?:grain|kernel)|hundred[- ]seed)\b",
    re.IGNORECASE)

# Two-letter species prefixes on gene names (SlCOL1 -> COL1, OsGW2 -> GW2).
_SPECIES_PREFIXES = ("sl", "os", "sb", "at", "zm", "ta", "gm", "hv", "bn", "nt", "sv", "si")


def _is_script_flag(flag: Any) -> bool:
    f = str(flag)
    if f in LEGACY_SCRIPT_FLAGS:
        return True
    return any(f.startswith(s) if s.endswith(":") else f == s for s in SCRIPT_FLAGS)


def _as_list(v: Any) -> List[Any]:
    if v is None or v == "":
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _truthy(v: Any) -> bool:
    return v is True or str(v).strip().lower() == "true"


def _dict(v: Any) -> Dict[str, Any]:
    return dict(v) if isinstance(v, dict) else {}


def _modifier_class(test: dict) -> str:
    """'loss' if every gene modifier < 1, 'gain' if every one > 1, else ''."""
    mods = [float(x) for x in _dict(test.get("m")).values()]
    if not mods:
        return ""
    if all(x < 1.0 for x in mods):
        return "loss"
    if all(x > 1.0 for x in mods):
        return "gain"
    return ""


def _direction(test: dict) -> Any:
    return light_io.normalise_direction(test.get("ed"))


def duplicates_of(by_id: List[dict]) -> Dict[str, str]:
    """{test id: id of the test it duplicates} for tests sorted by id.

    A test duplicates the lowest-id test with the same encoding key
    (validation_common.encoding_key, which split_duplicates also checks each flag
    against); that lowest one is not a duplicate.
    """
    first_of: Dict[str, str] = {}
    dup: Dict[str, str] = {}
    for t in by_id:
        tid, key = str(t.get("id", "")), encoding_key(t)
        if key in first_of:
            dup[tid] = first_of[key]
        else:
            first_of[key] = tid
    return dup


def papers_per_group(by_id: List[dict], duplicate_of: Dict[str, str]) -> Dict[str, int]:
    """{kept test id: distinct bare DOIs across it and its duplicates}, only where >= 2."""
    dois: Dict[str, set] = {}
    for t in by_id:
        tid = str(t.get("id", ""))
        doi = bare_doi(light_io.get_doi(t))
        if doi:
            dois.setdefault(duplicate_of.get(tid, tid), set()).add(doi)
    return {kept: len(d) for kept, d in dois.items() if len(d) >= 2}


def twins_of(by_id: List[dict]) -> Dict[str, str]:
    """{test id: first partner id} for same DOI and genes, opposite modifier class
    and opposite direction (tests sorted by id)."""
    twin: Dict[str, str] = {}
    for t in by_id:
        doi, cls, ed = bare_doi(light_io.get_doi(t)), _modifier_class(t), _direction(t)
        if not doi or not cls or ed not in ("increased", "decreased"):
            continue
        genes = sorted(str(g) for g in _as_list(t.get("ng")))
        for o in by_id:
            if (o is not t
                    and bare_doi(light_io.get_doi(o)) == doi
                    and sorted(str(g) for g in _as_list(o.get("ng"))) == genes
                    and {cls, _modifier_class(o)} == {"loss", "gain"}
                    and {ed, _direction(o)} == {"increased", "decreased"}):
                twin[str(t.get("id", ""))] = str(o.get("id", ""))
                break
    return twin


def _norm_part(text: Any) -> str:
    s = re.sub(r"\([^)]*\)", "", str(text)).lower()
    return re.sub(r"[^a-z0-9]", "", _PERT_WORDS.sub("", s))


def _part_forms(part: str) -> set:
    n = _norm_part(part)
    forms = {n} if n else set()
    for sp in _SPECIES_PREFIXES:
        if n.startswith(sp) and len(n) > len(sp) + 1:
            forms.add(n[len(sp):])
    return forms


def condition_unencoded(test: dict, network_nodes: set, members: Dict[str, List[str]],
                        mapped_components: Optional[Dict[str,str]] = None,
                        aliases: Optional[Dict[str,List[str]]] = None) -> bool:
    """True when a combined, rescue or treatment test leaves a part of ``g`` unencoded.

    ``g`` is split on " + ". A part is encoded when it names a node in ``m`` or ``exo``
    or a member (``mb``) or alias (``al``) of one, or a source-backed named component whose mapped node is encoded. Flag when a part names a network node that is not
    encoded (a condition dropped although its node exists), or when fewer nodes are
    encoded than ``g`` has parts and some part matches none of them (a condition with
    no node). Gene-only tests (single, double, triple mutants) are never flagged: a
    family mapped to one node is not a dropped condition.
    """
    if str(test.get("pt", "")).strip().lower() not in CONDITION_TYPES:
        return False
    parts = [p for p in re.split(r"\s\+\s", str(test.get("g", ""))) if p.strip()]
    if len(parts) < 2:
        return False
    encoded = set(_dict(test.get("m"))) | set(_dict(test.get("exo")))
    covered = set()
    for node in encoded:
        covered.add(_norm_part(node))
        covered.update(_norm_part(x) for x in members.get(node, []) or [])
        covered.update(_norm_part(x) for x in (aliases or {}).get(node, []) or [])
    # A source-backed treatment mapping may name the compound rather than the model node.
    covered.update(_norm_part(part) for part,node in (mapped_components or {}).items() if node in encoded)
    nodes = {_norm_part(n) for n in network_nodes}
    uncovered = [p for p in parts if not (_part_forms(p) & covered)]
    if any(_part_forms(p) & nodes for p in uncovered):
        return True
    return bool(uncovered) and len(encoded) < len(parts)


# A reader comparison that means wild type or a control (not a mutant or line). Cultivars and ecotypes the
# papers use as wild type are listed; a comparison not matched here is read as a mutant or line.
WILD_TYPE_REFERENCE = re.compile(
    r"\b(?:wild[-\u2010\u2011 ]?types?|WT|controls?|untreated|mock|non-?transgenic|empty[- ]vector|vector|"
    r"col(?:umbia)?(?:-0)?|ler|landsberg|nipponbare|b73|zhonghua\s*11|zh11|kitaake|fielder|"
    r"bobwhite|chinese spring|morex|golden promise|btx623|moneymaker|micro-?tom|ailsa craig|"
    r"williams\s*82|desiree|westar|zs11|tp309|lj11|dongjin|kasalath|9311|ws(?:-\d)?|wassilewskija|c24|m82|"
    r"w22|mo17|kronos|cadenza|null[- ]segregants?|azygous|negative[- ]transgenic)\b", re.IGNORECASE)
# Words that make a comparison a line even beside a wild-type word ("single mutants or wild-type plants").
_LINE_WORDS = {"mutant", "mutants", "single", "double", "triple", "quadruple", "parent", "parental"}


def is_wild_type(ref: Any, forms: set = frozenset()) -> bool:
    """A reader comparison means wild type (or a control) unless it names a line. Without a wild-type word it
    names a line. With one ("WT under warm conditions", "Col-0 controls", "det1-1 (Col-0)", "FRI-Col plants"), it
    names a line only when what is left names one of the test's own genes (``forms``, from gene_forms) or says
    mutant, single, double, triple or parent. Each side of "X or Y" is read on its own."""
    for part in re.split(r"\s+or\s+|;", str(ref)):
        if not part.strip():
            continue
        if not WILD_TYPE_REFERENCE.search(part):
            return False
        rest = WILD_TYPE_REFERENCE.sub(" ", part)
        words = [w for w in re.split(r"[\s(),;:+]+", rest) if w]
        if any(w.lower() in _LINE_WORDS for w in words) or any(
                _name_forms(x) & forms for w in words for x in [w, *re.split(r"::|/|[-\u2010\u2011]", w)]):
            return False
    return True


# Words that introduce the plants a test is compared with: the reference follows them within a few words.
_REFERENCE_BEFORE = re.compile(r"^(?:than|compared|relative|versus|vs|similar|resembl\w*|suppress\w*|"
                               r"abolish\w*|enhanc\w*|rescu\w*|restor\w*)$", re.IGNORECASE)
# ... or follow the reference ("ostb1 single mutant", "in the FRI background").
_REFERENCE_AFTER = re.compile(r"^(?:single|background|parent(?:al)?)$", re.IGNORECASE)
_ALLELE = re.compile(r"(?:[-_]\d+[a-z]?)+$")
EPISTASIS_TYPES = {"ep", "epistasis"}


def _name_forms(word: Any) -> set:
    """Normalised forms of one gene word: allele suffix dropped (det1-1 -> det1), species prefix dropped
    (oswrky72 -> wrky72), punctuation dropped (SNRK2.9 -> snrk29)."""
    w = _ALLELE.sub("", str(word).strip().lower())
    n = re.sub(r"[^a-z0-9]", "", w)
    forms = {n} if len(n) >= 2 else set()
    for sp in _SPECIES_PREFIXES:
        if n.startswith(sp) and len(n) >= len(sp) + 3:      # siz1 keeps no "z1"; ostb1 -> tb1
            forms.add(n[len(sp):])
    return forms


def _changed_nodes(test: dict, environment: set) -> List[str]:
    return [k for k, v in _dict(test.get("m")).items() if float(v) != 1.0 and k not in environment]


def gene_forms(test: dict, members: Dict[str, List[str]], environment: set = frozenset()) -> set:
    """Name forms of the test's changed non-ENVIRONMENT nodes: ids, their mb members, and the words of g that look
    like gene or allele names (they contain a digit: d61, ehd2), not filler such as "in", "Col" or "double"."""
    forms: set = set()
    for node in _changed_nodes(test, environment):
        for name in [node, *members.get(node, [])]:
            forms |= _name_forms(name)
    for part in re.split(r"\s\+\s", str(test.get("g", ""))):
        for word in _PERT_WORDS.sub(" ", re.sub(r"\([^)]*\)", "", part.lower())).split():
            if re.search(r"[a-z]", word) and re.search(r"\d", word) and not WILD_TYPE_REFERENCE.search(word):
                forms |= _name_forms(word)
    return forms


def reference_candidate(test: dict, environment: set) -> bool:
    """A multi-gene test compared with wild type or with wild type under a condition."""
    return (normalise_comparison_baseline(test.get("cb", "WT")) in ("WT", "condition")
            and len(_changed_nodes(test, environment)) >= 2)


def _word_cue(sentence: str, forms: set) -> bool:
    words = [w.strip(".,;:()[]'\"") for w in str(sentence).split()]
    names = [bool(_name_forms(w) & forms) for w in words]
    for i, w in enumerate(words):
        if _REFERENCE_BEFORE.match(w) and any(names[i + 1:i + 7]):
            return True
        if _REFERENCE_AFTER.match(w) and any(names[max(0, i - 3):i]):
            return True
    return False


def reference_line(test: dict, reader: Optional[dict], sentence: str, members: Dict[str, List[str]],
                   environment: set) -> bool:
    """A multi-gene test compared with wild type (or a condition) whose comparison names a mutant or line."""
    if REFERENCE_CHECKED in _as_list(test.get("fl")) or not reference_candidate(test, environment):
        return False
    if str(test.get("pt", "")).strip().lower() in EPISTASIS_TYPES:
        return True     # Step 1: pt epistasis means ed is against another mutant or line, which cb WT contradicts
    refs = [str(c.get("compared_with") or "").strip() for c in (reader or {}).get("comparisons") or []
            if isinstance(c, dict)]
    refs = [r for r in refs if r]
    if refs:            # the reader read the comparison: its answer decides
        forms = gene_forms(test, members, environment)
        return any(not is_wild_type(r, forms) for r in refs)
    forms = gene_forms(test, members, environment)
    return _word_cue(sentence, forms) or _word_cue(str(test.get("g", "")), forms)    # never across the join


def _opposite_class_ids(evidence: Optional[dict]) -> set:
    """Test ids whose evidence.json row carries the Step 1.6 opposite-class cue
    (written as a ``flags`` entry; a bare ``opposite_class_cue: true`` also counts)."""
    ids = set()
    for row in (evidence or {}).get("perturbations") or []:
        if not isinstance(row, dict):
            continue
        if (OPPOSITE_CLASS_FLAG in _as_list(row.get("flags"))
                or _truthy(row.get(OPPOSITE_CLASS_FLAG))):
            ids.add(str(row.get("id", "")))
    return ids


def _inverse_ids(raw: Optional[dict]) -> set:
    return {str(t.get("id", "")) for t in (raw or {}).get("perturbations") or []
            if isinstance(t, dict) and _truthy(t.get("inv"))}


def _shape_ids(raw: Optional[dict]) -> set:
    """Test ids whose Step 1 sentence describes a shape, for a composite trait only."""
    if not _as_list(((raw or {}).get("metadata") or {}).get("phenotype_components")):
        return set()
    return {str(t.get("id", "")) for t in (raw or {}).get("perturbations") or []
            if isinstance(t, dict) and SHAPE_WORDING.search(str(t.get("qt", "")))
            and not WHOLE_WORDING.search(str(t.get("qt", "")))}


def apply_checklist(tests: List[dict], evidence: Optional[dict],
                    raw: Optional[dict], network_nodes: Optional[set] = None,
                    members: Optional[Dict[str, List[str]]] = None,
                    self_baseline_ids: Optional[set] = None,
                    environment: Optional[set] = None,
                    component_mappings: Optional[Dict[str,Dict[str,str]]] = None,
                    aliases: Optional[Dict[str,List[str]]] = None) -> Dict[str, List[str]]:
    """Recompute the script-owned flags on every test (short-key dicts, as on disk).

    Mutates each test's ``fl`` only and returns ``{flag_type: [test ids]}`` for the
    types in FLAG_TYPES (ids in test-list order). ``network_nodes`` and ``members``
    (composite node -> ``mb``) come from the model's network file; without them only
    the parts-count half of ``condition_unencoded`` applies. ``environment`` (ENVIRONMENT node ids) keeps
    conditions out of the gene count of ``reference_line`` and finds ``environment_zero``.
    """
    network_nodes = set(network_nodes or ())
    environment = set(environment or ())
    ev_rows = {str(r.get("id", "")): r for r in (evidence or {}).get("perturbations") or [] if isinstance(r, dict)}
    qt = {str(r.get("id", "")): str(r.get("qt", "")) for r in (raw or {}).get("perturbations") or []
          if isinstance(r, dict)}
    members = dict(members or {})
    by_id = sorted(tests, key=lambda t: id_order(t.get("id", "")))
    opposite = _opposite_class_ids(evidence)
    inverse = _inverse_ids(raw)
    shape = _shape_ids(raw)
    duplicate_of = duplicates_of(by_id)
    n_papers = papers_per_group(by_id, duplicate_of)
    twin_of = twins_of(by_id)

    found: Dict[str, List[str]] = {k: [] for k in FLAG_TYPES}
    for t in tests:
        tid = str(t.get("id", ""))
        new: List[str] = []
        if tid in opposite:
            new.append("opposite_class")
        if tid in twin_of:
            new.append(f"twin:{twin_of[tid]}")
        if tid in duplicate_of:
            new.append(f"duplicate_of:{duplicate_of[tid]}")
        if tid in n_papers:
            new.append(f"n_papers:{n_papers[tid]}")
        mods = [float(x) for x in _dict(t.get("m")).values()]
        if (_dict(t.get("exo")) and any(x != 1.0 for x in mods)
                and normalise_comparison_baseline(t.get("cb", "WT")) == "WT"):
            new.append("baseline_suspect")
        if tid in (self_baseline_ids or ()):
            new.append("self_baseline")
        if _truthy(t.get("inv")) or tid in inverse:
            new.append("inv")
        if condition_unencoded(t, network_nodes, members, (component_mappings or {}).get(tid), aliases):
            new.append("condition_unencoded")
        row = ev_rows.get(tid, {})
        reader = row.get("reader") if isinstance(row.get("reader"), dict) else None
        # a duplicate is not scored; Step 3 gives it the resolution of the test it duplicates
        if tid not in duplicate_of and reference_line(t, reader, f"{row.get('quote') or ''} {qt.get(tid, '')}",
                                                      members, environment):
            new.append("reference_line")
        if tid in shape:
            new.append("shape_wording")
        if environment_zero(t, environment):
            new.append("environment_zero")
        for flag in new:
            found[flag.split(":", 1)[0]].append(tid)

        kept = [f for f in _as_list(t.get("fl")) if not _is_script_flag(f)]
        flags = kept + new
        if flags or "fl" in t:
            t["fl"] = flags
    return found


def environment_zero(test: dict, environment: set) -> bool:
    """An ENVIRONMENT node at 0 in the test arm (m) or the baseline line (bm)."""
    return any(node in environment and float(v) == 0.0
               for field in ("m", "bm") for node, v in _dict(test.get(field)).items())


def _read_optional(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        return light_io.read_raw(str(path))
    except (OSError, ValueError) as e:
        print(f"Warning: could not read {path} ({e}); its flags are not set", file=sys.stderr)
        return None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Add mechanical encoding flags (fl) to the reconciled tests.")
    parser.add_argument("network_dir", help="the run folder <NET>")
    parser.add_argument("--iteration", type=int, metavar="N",
                        help="flag refinement/iteration_N/'s tests snapshot instead")
    args = parser.parse_args(argv)

    net = Path(args.network_dir).resolve()
    paths = (best_model.iteration_paths(net, args.iteration) if args.iteration is not None
             else best_model.baseline_paths(net))
    if not paths.tests.exists():
        print(f"Error: tests file not found: {paths.tests}", file=sys.stderr)
        return 1
    try:
        data = light_io.read_raw(str(paths.tests), "reconciled")
    except (OSError, ValueError) as e:
        print(f"Error: cannot read {paths.tests}: {e}", file=sys.stderr)
        return 1
    tests = data.get("perturbations")
    if not isinstance(tests, list):
        print(f"Error: {paths.tests} has no perturbations list", file=sys.stderr)
        return 1

    evidence = _read_optional(net / "data" / "evidence.json")
    raw = _read_optional(net / "data" / "perturbation_dataset.json")
    network = _read_optional(paths.network)
    nodes = [n for n in (network or {}).get("nodes") or [] if isinstance(n, dict)]
    node_ids = {str(n.get("id")) for n in nodes if n.get("id")}
    members = {str(n.get("id")): [str(x) for x in _as_list(n.get("mb") or n.get("members"))]
               for n in nodes if n.get("mb") or n.get("members")}
    # tests compared with themselves, as the validators load them (environment nodes from the network)
    environment = {str(n.get("id")) for n in nodes
                   if light_io.normalise_node_type(n.get("ty") or n.get("type")) == "ENVIRONMENT"}
    try:
        self_ids = {p.test_id for p in load_perturbations(str(paths.tests), environment) if self_baseline(p)}
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"Warning: could not load the tests as the validators do ({e}); self_baseline not checked",
              file=sys.stderr)
        self_ids = set()
    before = copy.deepcopy(tests)
    aliases = {str(n["id"]):list(n.get("al") or []) for n in nodes if n.get("al")}
    review = _read_optional(net / "data" / "perturbation_reconciliation" / "review.json") if (net / "data" / "perturbation_reconciliation" / "review.json").exists() else {}
    # Only mappings with a saved exact source from the original test or its independent evidence
    # may satisfy a named component; the current encoded node is checked again above.
    from perturbation_reconciliation import exact_quote
    original = {row["id"]:row for row in (raw or {}).get("perturbations",[])}
    source = {row["id"]:row for row in (evidence or {}).get("perturbations",[])}
    mapped = {}
    for row in (review or {}).get("decisions",[]):
        tid=row.get("id")
        if tid not in original or row.get("decision")!="encoded":
            continue
        mapped[tid]={mapping["component"]:mapping["node"] for mapping in row.get("component_mappings",[])
                     if mapping.get("component") and mapping.get("node")
                     and exact_quote(mapping.get("quote"),original[tid],source.get(tid,{}))}
    found = apply_checklist(tests, evidence, raw, node_ids, members, self_ids, environment, mapped, aliases)
    light_io.dump_slim(str(paths.tests), data, "reconciled")

    changed = sum(1 for a, b in zip(before, tests) if a.get("fl") != b.get("fl"))
    print(f"Encoding checklist ({paths.label}): {paths.tests} — {len(tests)} tests, "
          f"flags changed on {changed}")
    for kind in FLAG_TYPES:
        ids = found[kind]
        print(f"  {kind}: {len(ids)}" + (f" ({', '.join(ids)})" if ids else ""))
    # what the paper compared each reference_line test with, for Step 3 to check against the sentence
    readers = {str(r.get("id", "")): r.get("reader") for r in (evidence or {}).get("perturbations") or []
               if isinstance(r, dict) and isinstance(r.get("reader"), dict)}
    by_id = {str(t.get("id", "")): t for t in tests}
    for tid in found["reference_line"]:
        t = by_id[tid]
        comps = "; ".join(f"{c['compared_with']} → {c.get('direction') or ''}"
                          for c in (readers.get(tid) or {}).get("comparisons") or []
                          if isinstance(c, dict) and c.get("compared_with"))
        print(f"    {tid} {t.get('g', '')} | cb {t.get('cb', 'WT')} | ed {t.get('ed', '')} | "
              f"reader: {comps or 'none'}")
    if evidence is None:
        print("  (no data/evidence.json: opposite_class not checked)")
    if network is None:
        print("  (no network file: condition_unencoded checks encoded node counts only)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
