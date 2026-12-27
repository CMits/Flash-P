#!/usr/bin/env python3
"""
FLASH-P - Network Structure QA Check

Deterministic structural validator for the reported model. Runs the checks
listed below that can be verified without biological judgment, reports
violations, and optionally auto-repairs the safely-fixable ones.

The audited network is the reported model (best_model.best_model): the best
refinement iteration's network_snapshot.json if refinement ran, else
network/network.json. --iteration N audits one iteration, --baseline the
baseline. Evidence, curated edges and the raw dataset always come from <NET>/data/.

The 9 checks:
  1. Connectivity: every node must reach the PHENOTYPE via a directed path.
  2. DOI presence and shape: every edge must carry a well-formed 10.xxxx/yyy DOI.
  3. Node naming conventions: regex per node type, plus casing consistency
     (the same symbol spelled in two casings is an issue).
  4. is_source flag correctness: is_source=true iff node has no incoming edges.
  5. Phenotype node sanity: exactly one PHENOTYPE-typed node matching metadata and,
     when recorded, the Step 1 phenotype_node in data/perturbation_dataset.json;
     never a negated or directional name (NEGATED_PREFIXES).
  6. Evidence, per data/evidence.json (pipeline Step 1.6: evidence_compare.py).
     Fails ONLY for (a) an ungrounded edge whose two endpoints are both concrete
     (GENE, PROTEIN_COMPLEX, HORMONE, METABOLITE, REGULATORY_RNA), (b) an edge
     with no evidence record, or (c) a member of a composite node (``mb``) that is
     not a source or target in data/curated_edges.json. A composite edge is matched
     through its members (evidence_join.match_edge_detail). Substituted DOIs,
     ungrounded edges touching a PROCESS/ENVIRONMENT/PHENOTYPE node, and all test
     statuses are reported only.
  7. Raw dataset checksum: data/perturbation_dataset.json must still match the
     perturbation_dataset_sha256 recorded in evidence.json by Step 1.6 (skipped
     with a note when evidence.json carries no checksum).
  8. Relabel quote gate (refinement iterations): every relabelled test — its label
     differs from ed0, from its iteration_0 label, or (once baseline_checksums.json
     exists) from its data/ label (best_model.relabels_and_removals, the definition
     export and the Studio also use) — needs a fix, in this or an earlier iteration,
     with its test_id, a DOI and a verbatim quote; every test_exclusion fix needs a
     test_id and a reason. A test present in iteration_0 but missing from the
     audited iteration N >= 1 needs a test_exclusion fix of its own (test_id and
     reason), or it blocks as a silent removal; an audited iteration with no tests
     snapshot blocks when iteration_0 has one. On every audit, the baseline too:
     a duplicate_of: flag the encoding checklist would not set blocks
     (unverified_duplicate_flags). Tests added during refinement are reported only.
     --check-quotes also looks each quote up in its paper (networked; information
     only; never blocks, and never raises).

Checks 2 and 6 are deliberately separate. A DOI can be perfectly formed, resolve
to a real paper, and still be the wrong citation — that is in fact the common
failure, and no amount of string checking finds it. Check 2 catches typos;
check 6 reports what happened when the paper was actually read.

Usage:
    python check_network_structure.py <network_dir> [--dry-run] [--fix] [--backup]
                                      [--iteration N | --baseline] [--check-quotes]

Exit codes:
    0 = all checks pass (or --fix resolved all auto-fixable issues)
    1 = one or more checks failed
    2 = the audited network file is missing, or --fix was asked of a refinement snapshot

Advisory lines (report only, never in the exit code): phenotype activators above 5,
positive feedback loops (loop_gain.py), gene nodes that may be one gene modelled twice, untested source nodes above 60%, encoding-flag counts, baseline files (network/ and the
reconciled tests) or their iteration_0 snapshots changed after refinement started,
and flash_p_version consistency.

Auto-fixable: checks 1 (connectivity) and 4 (is_source), on network/network.json
only. --fix writes short-key JSON through light_io.dump_slim; the equation files
must then be regenerated.
Not auto-fixable: checks 2 (DOI), 3 (naming), 5 (phenotype sanity), 6 (evidence),
7 (raw-dataset checksum), 8 (relabel quote gate).

The script is non-blocking: it is NOT registered as a settings.json hook.
Run it manually or from the BUILDER agent's post-build self-check.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

from pydantic import ValidationError

import best_model
import encoding_checklist
import evidence_join
import light_io
import snapshot_iteration
from best_model import ModelPaths
from provenance import bare_doi
from provenance.resolve import CO_MENTIONED, DATABASE, SUBSTITUTED, UNGROUNDED
from schemas.common import DOI_RE  # the one DOI-shape regex (bare 10.xxxx/suffix)
from validation_common import DUPLICATE_FLAG_PREFIX, held_out_ids, id_order

# Both endpoints of these types -> an ungrounded edge between them blocks (check 6a).
CONCRETE_TYPES = frozenset({"GENE", "PROTEIN_COMPLEX", "HORMONE", "METABOLITE",
                            "REGULATORY_RNA"})

# Pass/fail checks, in report order. The version-consistency scan is advisory only.
CHECK_KEYS = ("check_1_connectivity", "check_2_doi", "check_3_naming",
              "check_4_is_source", "check_5_phenotype", "check_6_evidence",
              "check_7_raw_checksum", "check_8_relabels", "check_9_direct_edges")

# Check 5: a phenotype node named for a direction or a negation (Reduced_Height,
# Non_Shattering) makes every expected direction a double negative (addendum P5).
NEGATED_PREFIXES = ("Non_", "Not_", "No_", "Loss_of_", "Reduced_", "Increased_",
                    "Decreased_", "Delayed_")

FIX_SNAPSHOT_REFUSED = ("--fix edits network/network.json only; refinement snapshots are "
                        "edited by REFINEMENT")

# Advisory encoding-flag types (PIPELINE_REFERENCE Encoding flags); anything else is "other".
ENCODING_FLAG_TYPES = ("opposite_class", "twin", "duplicate_of", "n_papers", "baseline_suspect",
                       "inv", "polarity_suspect", "paralog_suspect", "condition_unencoded",
                       "reference_line", "reference_checked", "shape_wording",
                       "environment_zero")

EQUATION_REGEN_WARNING = (
    "WARNING: --fix rewrote network/network.json only. algebraic_equations.json, "
    "ode_equations.json and node_annotations.json still describe the old network - "
    "regenerate them (Step 2, BUILDER) before running the validators."
)


# ---------------------------------------------------------------------------
# Naming conventions per node type
# ---------------------------------------------------------------------------

# Gene and complex symbols follow each species' own nomenclature (SlGLK2, OsMADS1,
# Zm.ZCN8, At-FT), so casing alone is not an error here; mixed casing of ONE symbol
# is, and find_casing_conflicts() catches that.
_SYMBOL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.\-]*$")

# Pragmatic regexes - permissive enough for valid abbreviations (GA, T6P, ABA)
# but strict enough to catch obvious case-inconsistency typos.
NAMING_REGEX = {
    "GENE":             _SYMBOL_RE,                             # BRC1, SlGLK2, Os.MADS1
    "PROTEIN_COMPLEX":  _SYMBOL_RE,                              # SMXL678, DELLA
    "HORMONE":          re.compile(r"^[A-Z][A-Za-z0-9_]*$"),    # Strigolactone, GA, T6P
    "METABOLITE":       re.compile(r"^[A-Z][A-Za-z0-9_]*$"),    # Sucrose, T6P
    "ENVIRONMENT":      re.compile(r"^[A-Z][A-Za-z0-9_]*$"),    # Low_R_FR, Photoperiod
    "PHENOTYPE":        re.compile(r"^[A-Z][A-Za-z0-9_]*$"),    # Shoot_Branching
    "REGULATORY_RNA":   re.compile(r"^[a-z]+[0-9A-Z]"),         # miR156, lncRNA42
}


def find_casing_conflicts(nodes: List[Dict]) -> List[List[str]]:
    """Node ids that differ only by letter case (e.g. BRC1 and Brc1), one list per symbol."""
    groups: Dict[str, Set[str]] = {}
    for n in nodes:
        nid = str(n.get("id", ""))
        groups.setdefault(nid.upper(), set()).add(nid)
    return sorted(sorted(g) for g in groups.values() if len(g) > 1)


# ---------------------------------------------------------------------------
# Check 6: Evidence grounding (reads data/evidence.json)
# ---------------------------------------------------------------------------

def check_members_curated(network_dir: Path,
                          members: Dict[str, List[str]]) -> Dict[str, Any]:
    """Every member of every composite node, and every alias of a node (``al``), must be a
    source or target of some edge in data/curated_edges.json (case-insensitive): a member or
    alias nobody curated is a gene the network claims without evidence. Skipped, and said so,
    without curated_edges.json."""
    if not members:
        return {"members_checked": True, "members_not_curated": [], "members_message": ""}
    cur = network_dir / "data" / "curated_edges.json"
    if not cur.exists():
        return {"members_checked": False, "members_not_curated": [],
                "members_message": "no data/curated_edges.json - composite members and aliases not checked"}
    try:
        raw = light_io.read_raw(str(cur), "curated_edges")
    except (ValueError, OSError) as e:          # JSONDecodeError is a ValueError
        return {"members_checked": False, "members_not_curated": [],
                "members_message": f"unreadable curated_edges.json: {e}"}
    curated: Set[str] = set()
    for e in raw.get("edges", []) or []:
        if isinstance(e, dict):
            for k in ("s", "t", "source", "target"):
                if e.get(k):
                    curated.add(str(e[k]).upper())
    missing = [{"node": node, "member": m} for node, mbs in members.items()
               for m in mbs if m.upper() not in curated]
    return {"members_checked": True, "members_not_curated": missing, "members_message": ""}


def check_evidence(net_dir: Path, edges: List[Dict],
                   nodes: List[Dict] | None = None) -> Dict[str, Any]:
    """Summarise <net_dir>/data/evidence.json against the edges of the audited network.

    ``net_dir`` is the run folder, passed explicitly: a refinement snapshot lives in
    refinement/iteration_N/, so the data folder cannot be derived from its path.

    Blocks (``passed`` False) on exactly three things (spec §2.3, addendum P6):
      (a) an edge whose status normalises to ``ungrounded`` and whose source and
          target are both concrete types (CONCRETE_TYPES);
      (b) an edge with no evidence record (e.g. added by refinement after Step 1.6);
      (c) a composite member missing from data/curated_edges.json (check_members_curated).
    A composite edge with no record of its own takes the best record among its member
    substitutions; ``composite_matches`` names the member edge that supplied it, and
    (a) is applied to the composite edge's own endpoint types.
    Everything else is reported, not blocked: edges citing a substituted DOI,
    ungrounded edges that touch a PROCESS, ENVIRONMENT or PHENOTYPE node, and every
    perturbation-test status. ``co-mentioned`` and ``database`` (a KEGG reaction in the
    species' pathway maps) count as grounded; ``substituted`` does not.

    The join is on (source, target, sign) because an edge id is not guaranteed to
    survive from ``curated_edges.json`` to ``network.json`` (BUILDER keeps the
    curated id, but older networks renumbered); when several records share that
    key, the one citing the edge's own DOI wins, else the best status (see
    evidence_join.pick_record).
    """
    # composites ground through their members, a node with aliases also through its aliases
    members = evidence_join.grounding_sets(nodes)
    member_report = check_members_curated(Path(net_dir), members)
    ev_file = Path(net_dir) / "data" / "evidence.json"
    if not ev_file.exists():
        return {
            "present": False,
            "passed": False,
            "blocking": [],
            "message": (f"no {ev_file.name} — this network's citations have never been "
                        f"checked against the papers. Run Step 1.6 "
                        f"(Agent/ORCHESTRATOR.md: evidence_prepare.py, the evidence "
                        f"readers, evidence_compare.py <NET> --apply)"),
            **member_report,
        }
    try:
        ev = json.loads(ev_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        return {"present": True, "passed": False, "blocking": [],
                "message": f"unreadable evidence.json: {e}", **member_report}

    ntype = {n.get("id"): light_io.normalise_node_type(n.get("type", ""))
             for n in (nodes or [])}
    by_edge = evidence_join.index_edges(ev)

    counts = {CO_MENTIONED: 0, SUBSTITUTED: 0, DATABASE: 0, UNGROUNDED: 0}
    ungrounded: List[Dict] = []
    blocking: List[Dict] = []
    unchecked: List[Dict] = []
    database: List[Dict] = []       # grounded by KEGG reactions: listed so the reaction is citable
    composite_matches: List[Dict] = []
    for e in edges:
        rec, via = evidence_join.match_edge_detail(e, by_edge, members)
        if rec is None:
            unchecked.append({"source": e.get("source"), "target": e.get("target"),
                              "sign": e.get("sign")})
            continue
        st = evidence_join.status_of(rec)
        counts[st] = counts.get(st, 0) + 1
        if via is not None:
            composite_matches.append({"source": e.get("source"), "target": e.get("target"),
                                      "via_source": via[0], "via_target": via[1],
                                      "status": st})
        if st == DATABASE:
            database.append({"source": e.get("source"), "target": e.get("target"),
                             "reason": rec.get("verification_reason", "") or ""})
        if st == UNGROUNDED:
            item = {"source": e.get("source"), "target": e.get("target"),
                    "source_type": ntype.get(e.get("source"), ""),
                    "target_type": ntype.get(e.get("target"), ""),
                    "doi": rec.get("doi", "") or "",
                    "reason": rec.get("verification_reason", "") or ""}
            ungrounded.append(item)
            if item["source_type"] in CONCRETE_TYPES and item["target_type"] in CONCRETE_TYPES:
                blocking.append(item)

    total = len(edges)
    grounded = counts[CO_MENTIONED] + counts[DATABASE]
    summary = ev.get("summary", {})

    # Perturbation tests are claims about the literature exactly as much as edges are,
    # so their statuses are counted and listed — but reported only, never blocking.
    # The BUILDER and JUDGE run this check, so a held-back test is counted but never listed
    # (CLAUDE.md -> Held-out rule).
    pcounts = {CO_MENTIONED: 0, SUBSTITUTED: 0, DATABASE: 0, UNGROUNDED: 0}
    pungrounded: List[Dict] = []
    held = held_out_ids(net_dir)
    for r in ev.get("perturbations", []):
        st = evidence_join.status_of(r)
        pcounts[st] = pcounts.get(st, 0) + 1
        if st == UNGROUNDED and r.get("id", "") not in held:
            pungrounded.append({"id": r.get("id", ""), "gene": r.get("g", ""),
                                "pt": r.get("pt", ""), "ed": r.get("ed", ""),
                                "doi": r.get("doi", ""),
                                "reason": r.get("verification_reason", "") or ""})
    ptotal = sum(pcounts.values())
    pgrounded = pcounts[CO_MENTIONED] + pcounts[DATABASE]

    return {
        "present": True,
        "counts": counts,
        "grounded": grounded,
        "total_edges": total,
        "grounded_pct": round(100.0 * grounded / total, 1) if total else 0.0,
        "ungrounded": ungrounded,
        "blocking": blocking,
        "database": database,
        # Edges added after verification ran — the network changed and nobody re-checked.
        "unchecked": unchecked,
        "pert_counts": pcounts,
        "pert_grounded": pgrounded,
        "pert_total": ptotal,
        "pert_grounded_pct": round(100.0 * pgrounded / ptotal, 1) if ptotal else 0.0,
        "pert_ungrounded": pungrounded,
        "papers": summary.get("papers", 0),
        "papers_with_fulltext": summary.get("papers_with_fulltext", 0),
        "composite_matches": composite_matches,
        **member_report,
        "passed": not blocking and not unchecked and not member_report["members_not_curated"],
    }


# ---------------------------------------------------------------------------
# Check 7: raw perturbation dataset unchanged since Step 1.6
# ---------------------------------------------------------------------------

def check_raw_checksum(network_dir: Path) -> Dict[str, Any]:
    """Compare data/perturbation_dataset.json with the checksum Step 1.6 recorded.

    The raw dataset is read-only after Step 1.6 (spec §5.3): a label edited in the raw
    file instead of through a quote-gated refinement fix would silently change fit.
    Fails only when evidence.json carries ``perturbation_dataset_sha256`` and it
    differs; without the key (networks verified before trim3) the check is skipped.
    """
    ev_file = network_dir / "data" / "evidence.json"
    raw = network_dir / "data" / "perturbation_dataset.json"
    if not ev_file.exists():
        return {"checked": False, "passed": True,
                "message": "no data/evidence.json, so no recorded checksum"}
    try:
        ev = json.loads(ev_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"checked": False, "passed": True,
                "message": "evidence.json unreadable (reported by check 6)"}
    meta = ev.get("metadata") if isinstance(ev.get("metadata"), dict) else {}
    recorded = meta.get("perturbation_dataset_sha256") or ev.get("perturbation_dataset_sha256") or ""
    if not recorded:
        return {"checked": False, "passed": True,
                "message": "evidence.json has no perturbation_dataset_sha256 "
                           "(recorded by verify_evidence.py from trim3 on)"}
    if not raw.exists():
        return {"checked": True, "passed": False, "recorded": recorded, "actual": "",
                "message": "data/perturbation_dataset.json is missing"}
    actual = light_io.sha256_file(str(raw))
    ok = actual == recorded
    return {"checked": True, "passed": ok, "recorded": recorded, "actual": actual,
            "message": "" if ok else (f"perturbation_dataset.json changed after Step 1.6 "
                                      f"(recorded {recorded[:12]}..., now {actual[:12]}...)")}


# ---------------------------------------------------------------------------
# Check 8: relabel quote gate (refinement iterations; addendum P3, spec §5.3)
# ---------------------------------------------------------------------------

QUOTE_CHECKS_NOT_RUN = "not run (pass --check-quotes)"


def _tests_of(path: Path) -> List[Dict]:
    """Short-key test rows of a reconciled tests file; [] when missing or unreadable."""
    return best_model.read_test_rows(path)


def unverified_duplicate_flags(tests: List[Dict]) -> List[Dict]:
    """Every ``duplicate_of:<id>`` flag the encoding checklist would not set
    (encoding_checklist.duplicates_of on the same tests): ``[{"id", "claims"}]``. The
    validators ignore such a flag, but it means the flags were edited by hand or are stale."""
    by_id = sorted(tests, key=lambda t: id_order(t.get("id", "")))
    expected = encoding_checklist.duplicates_of(by_id)
    out: List[Dict] = []
    for t in tests:
        tid = str(t.get("id", ""))
        fl = t.get("fl") if "fl" in t else t.get("flags")
        for flag in ([fl] if isinstance(fl, str) else list(fl or [])):
            flag = str(flag)
            if flag.startswith(DUPLICATE_FLAG_PREFIX):
                claims = flag[len(DUPLICATE_FLAG_PREFIX):]
                if expected.get(tid) != claims:
                    out.append({"id": tid, "claims": claims})
    return out


def _raw_test_ids(net_dir: Path) -> Set[str]:
    raw = Path(net_dir) / "data" / "perturbation_dataset.json"
    if not raw.exists():
        return set()
    try:
        rows = light_io.read_raw(str(raw), "perturbation_dataset").get("perturbations", [])
    except (ValueError, OSError):
        return set()
    return {_text(r.get("id")) for r in rows or [] if isinstance(r, dict)}


def _fixes_up_to(net_dir: Path, n: int) -> List[Tuple[int, Dict]]:
    """(iteration, fix) for every fixes_applied.json entry of iterations 0..n."""
    out: List[Tuple[int, Dict]] = []
    for k in best_model.iteration_numbers(net_dir):
        f = best_model.iteration_dir(net_dir, k) / "fixes_applied.json"
        if k > n or not f.exists():
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        fixes = d.get("fixes", []) if isinstance(d, dict) else d
        out.extend((k, fx) for fx in fixes or [] if isinstance(fx, dict))
    return out


def _text(v: Any) -> str:
    return str(v or "").strip()


def _sign_of_direction(ed: Any) -> int:
    return {"increased": 1, "decreased": -1}.get(light_io.normalise_direction(_text(ed)), 0)


def lookup_quotes(items: List[Dict]) -> List[Dict]:
    """provenance.quote.check_quote_on_record for each {id, doi, quote, sign}. Networked:
    uses the paper cache and the default settings of verify_evidence.py (same Store, same
    Config defaults, same batched prefetch). Only called with --check-quotes.

    Never raises: the whole lookup (import, Store, prefetch, the per-item loop) is wrapped,
    so a broken cache, a network error or any other failure still returns one row per item
    (outcome "unverifiable") rather than losing the audit's exit code to a traceback."""
    if not items:
        return []
    try:
        import verify_evidence                              # heavy: import only when asked
        from provenance import Config, Store
        from provenance.quote import check_quote_on_record
        from provenance.store import default_path
        cfg = Config(max_rounds=3, candidates_per_round=8, fulltext=True, offline=False)
        out: List[Dict] = []
        with Store(default_path()) as store:
            verify_evidence.prefetch_papers(items, store, cfg, quiet=True)
            for it in items:
                try:
                    qc = check_quote_on_record(it["quote"], it["doi"], it["sign"], store, cfg)
                    out.append({"id": it["id"], "doi": it["doi"], "outcome": qc.outcome,
                                "direction_ok": qc.direction_ok})
                except Exception as exc:      # one failed lookup must not lose the others
                    out.append({"id": it["id"], "doi": it["doi"], "outcome": "unverifiable",
                                "direction_ok": None,
                                "note": f"{type(exc).__name__}: {exc}"})
        return out
    except Exception as exc:                  # the lookup machinery itself is unavailable
        return [{"id": it.get("id"), "doi": it.get("doi"), "outcome": "unverifiable",
                 "direction_ok": None, "note": f"{type(exc).__name__}: {exc}"} for it in items]


def check_relabels(net_dir: Path, paths: ModelPaths,
                   check_quotes: bool = False) -> Dict[str, Any]:
    """Check 8. Relabels and removals are defined once, by
    ``best_model.relabels_and_removals`` (export and the Studio use the same): a test is
    relabelled when its label differs from ``ed0``, from its iteration_0 label, or — once
    ``baseline_checksums.json`` exists — from its label in
    ``data/reconciled_perturbation_dataset.json``, so an ``ed0`` set to the new label or an
    edit to iteration_0 does not hide it. Blocks (a) a relabel with no fix in iterations
    0..N whose ``test_id`` is the test and whose ``doi`` and ``quote`` are non-empty, (b) a
    ``test_exclusion`` fix with an empty ``reason`` or ``test_id``, (c) a test present in
    iteration_0 but missing from the audited iteration N >= 1 with no ``test_exclusion``
    fix of its own (silent removal — dropping an inconvenient test is another way to
    inflate fit), (d) an audited iteration with no tests snapshot while iteration_0 has one,
    and (e) a ``duplicate_of:`` flag the encoding checklist would not set (a hand-written
    flag used to drop a test from scoring). (e) is checked on the baseline too, since the
    validators score it. Reported only: tests added during refinement (in the audited
    iteration, not in iteration_0) and whether each is in data/perturbation_dataset.json.
    The quote lookup is information only (a content gate is a Plan 4 decision) and never
    raises."""
    net_dir = Path(net_dir)
    tests = _tests_of(paths.tests)
    unverified = unverified_duplicate_flags(tests)
    if paths.iteration is None:
        why = ("refinement did not run" if not best_model.refinement_ran(net_dir) else
               "baseline audited; relabels are checked on refinement iterations")
        return {"passed": not unverified, "skipped": why, "relabels": 0, "gated": 0,
                "excluded": 0, "unquoted_relabels": [], "exclusions_without_reason": [],
                "relabels_without_ed0": [], "removed_without_exclusion": [],
                "unverified_duplicate_flags": unverified, "added_during_refinement": [],
                "missing_tests_snapshot": False,
                "quote_checks": QUOTE_CHECKS_NOT_RUN, "message": ""}

    changes = best_model.relabels_and_removals(net_dir, paths)
    fixes = _fixes_up_to(net_dir, paths.iteration)
    quoted: Dict[str, Dict] = {}
    for _k, fx in fixes:                     # latest qualifying fix per test wins
        if _text(fx.get("test_id")) and _text(fx.get("doi")) and _text(fx.get("quote")):
            quoted[_text(fx.get("test_id"))] = fx

    label_of = {_text(t.get("id", t.get("test_id"))): _text(t.get("ed") or t.get("expected_direction"))
                for t in tests}
    relabels = [{"id": tid, "ed0": original, "ed": label_of.get(tid, "")}
                for tid, original in changes.relabels.items()]
    unquoted = [r for r in relabels if r["id"] not in quoted]
    exclusions = [(k, fx) for k, fx in fixes if _text(fx.get("action")) == "test_exclusion"]
    bad_exclusions = [{"iteration": k, "test_id": _text(fx.get("test_id"))}
                      for k, fx in exclusions
                      if not _text(fx.get("reason")) or not _text(fx.get("test_id"))]
    excluded_with_reason = {_text(fx.get("test_id")) for _k, fx in exclusions
                            if _text(fx.get("test_id")) and _text(fx.get("reason"))}
    removed_without_exclusion = [{"id": tid} for tid in changes.removed
                                 if tid not in excluded_with_reason]
    raw_ids = _raw_test_ids(net_dir) if changes.added else set()
    added = [{"id": tid, "in_raw_dataset": tid in raw_ids} for tid in changes.added]
    # (d): iteration_0 has tests to compare with, the audited iteration has none
    snapshot_blocks = (changes.tests_snapshot_missing and paths.iteration != 0
                       and best_model._exists(best_model.iteration_paths(net_dir, 0).tests))

    quote_checks: Union[str, List[Dict]] = QUOTE_CHECKS_NOT_RUN
    if check_quotes:
        items = [{"id": r["id"], "doi": _text(quoted[r["id"]].get("doi")),
                  "quote": _text(quoted[r["id"]].get("quote")),
                  "sign": _sign_of_direction(r["ed"])}
                 for r in relabels if r["id"] in quoted]
        quote_checks = lookup_quotes(items)

    if snapshot_blocks:
        message = f"{paths.label} has no tests snapshot"
    elif not tests:
        message = f"no tests snapshot in {paths.label}: relabels not checked"
    elif paths.iteration != 0 and not changes.has_iteration0:
        message = ("no iteration_0 snapshot: relabels without ed0 and silent removals "
                   "cannot be detected")
    else:
        message = ""

    return {"passed": not (unquoted or bad_exclusions or removed_without_exclusion
                           or unverified or snapshot_blocks),
            "relabels": len(relabels), "gated": len(relabels) - len(unquoted),
            "excluded": len(exclusions),
            "unquoted_relabels": unquoted, "exclusions_without_reason": bad_exclusions,
            "relabels_without_ed0": list(changes.without_ed0),
            "removed_without_exclusion": removed_without_exclusion,
            "unverified_duplicate_flags": unverified,
            "added_during_refinement": added,
            "missing_tests_snapshot": snapshot_blocks,
            "message": message,
            "quote_checks": quote_checks}


# ---------------------------------------------------------------------------
# Check 5 (part): the phenotype node Step 1 fixed
# ---------------------------------------------------------------------------

def step1_phenotype_node(net_dir: Path) -> str:
    """metadata.phenotype_node of data/perturbation_dataset.json ('' when not recorded,
    as in runs made before Plan 3)."""
    raw = Path(net_dir) / "data" / "perturbation_dataset.json"
    if not raw.exists():
        return ""
    try:
        d = light_io.read_raw(str(raw), "perturbation_dataset")
    except (ValueError, OSError):
        return ""
    meta = d.get("metadata") if isinstance(d.get("metadata"), dict) else {}
    return str(meta.get("phenotype_node") or "").strip()


# ---------------------------------------------------------------------------
# Advisory lines: reported, never counted in the exit code
# ---------------------------------------------------------------------------

def encoding_flag_counts(tests_path: Path) -> Dict[str, int]:
    """Tests carrying each encoding flag type in the audited tests file (``fl``)."""
    counts = {k: 0 for k in ENCODING_FLAG_TYPES + ("other",)}
    if not Path(tests_path).exists():
        return counts
    try:
        raw = light_io.read_raw(str(tests_path), "reconciled")
    except (ValueError, OSError):
        return counts
    for t in raw.get("perturbations", []) or []:
        for flag in (t.get("fl") or t.get("flags") or []) if isinstance(t, dict) else []:
            head = str(flag).split(":", 1)[0]
            counts[head if head in ENCODING_FLAG_TYPES else "other"] += 1
    return counts


def modified_after_refinement(net_dir: Path) -> Union[List[str], str]:
    """Files whose sha256 differs from refinement/iteration_0/baseline_checksums.json: the
    baseline files listed there, and the iteration_0 snapshots of them (byte copies at
    ``snapshot_iteration.py init``, so the same checksums apply; iteration_0 is check 8's
    reference). "not recorded" without that file. curated_edges.json and evidence.json are
    not listed: REFINEMENT appends the edges it adds to them."""
    f = Path(net_dir) / "refinement" / "iteration_0" / best_model.BASELINE_CHECKSUMS
    if not f.exists():
        return "not recorded"
    try:
        recorded = json.loads(f.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return "not recorded"
    if not isinstance(recorded, dict):
        return "not recorded"
    snapshots = {f"refinement/iteration_0/{name}": recorded[rel]
                 for rel, name in snapshot_iteration.BASELINE_MODEL.items() if rel in recorded}
    changed = []
    for rel, sha in sorted(recorded.items()) + sorted(snapshots.items()):
        p = Path(net_dir) / rel
        if not p.exists() or light_io.sha256_file(str(p)) != sha:
            changed.append(rel)
    return changed


def _trait_set(phenotype) -> Set[str]:
    """One trait ID, several (a merged network), or none, as a set."""
    if not phenotype:
        return set()
    return {phenotype} if isinstance(phenotype, str) else set(phenotype)


_GENE_LIKE = {"GENE", "PROTEIN_COMPLEX", "REGULATORY_RNA"}
_ACTION_WORDS = re.compile(r"\b(?:acts?|promotes?|represses?|induces?|activates?|inhibits?|suppresses?|"
                           r"targets?|targeting|expressed|recruits?|relocalises?|degrades?|binds?|"
                           r"interacts?|regulates?|for|in|of\s+the)\b", re.I)


def possible_redundant_nodes(nodes: List[Dict], net_dir: Path) -> List[Dict[str, str]]:
    """Gene nodes that may be one gene modelled twice (BUILDER_AGENT.md §9.1 *One gene, one
    node*): a node whose ``ortholog_of`` note (``network/node_annotations.json``) names another
    gene node of the network, or two gene nodes with the same full name after an explicit
    literature species prefix is removed. Advisory only: the BUILDER or the JUDGE assesses
    identity, functional conservation and focal-species relevance before choosing an alias."""
    genes = {n.get("id"): n for n in nodes
             if light_io.normalise_node_type(n.get("type", n.get("ty", ""))) in _GENE_LIKE}
    found: List[Dict[str, str]] = []
    seen: Set[frozenset] = set()

    def add(a: str, b: str, why: str) -> None:
        key = frozenset((a, b))
        if a != b and key not in seen:
            seen.add(key)
            found.append({"node": a, "other": b, "why": why})

    ann_path = Path(net_dir) / "network" / "node_annotations.json"
    try:
        ann = json.loads(ann_path.read_text(encoding="utf-8")).get("annotations", [])
    except (OSError, ValueError):
        ann = []
    for a in ann:
        node = a.get("n", a.get("node"))
        m = re.search(r"ortholog_of:\s*([^;,.(]*)", str(a.get("desc", a.get("description", ""))))
        if node not in genes or not m:
            continue
        # the note names the gene ("rice ortholog of pea RMS5", "Arabidopsis MAX2"); what it acts
        # on comes after a verb ("…, promotes COP1") and is not the gene
        named = re.split(_ACTION_WORDS, m.group(1), maxsplit=1)[0]
        for other in genes:
            if other != node and re.search(r"(?<![\w-])" + re.escape(other) + r"(?![\w-])", named):
                add(node, other, f"ortholog_of note names {other}")
    # A species-qualified full name (e.g. a binomial followed by a gene name) can hide a
    # candidate from exact-name grouping. Recognize only binomials recorded in the edge
    # evidence, never infer homology by stripping letters from a gene symbol.
    species_prefixes: Set[str] = set()
    try:
        evidence = json.loads((Path(net_dir) / "data" / "evidence.json").read_text(encoding="utf-8"))
        for row in evidence.get("edges", []):
            species = row.get("species") or (row.get("reader") or {}).get("species") or ""
            if isinstance(species, str) and re.fullmatch(r"[A-Z][a-z]+ [a-z][a-z-]+", species.strip()):
                species_prefixes.add(species.strip().lower() + " ")
    except (OSError, ValueError):
        pass

    by_name: Dict[str, List[str]] = {}
    for gid, n in genes.items():
        fn = str(n.get("full_name", n.get("fn", "")) or "").strip().lower()
        for prefix in species_prefixes:
            if fn.startswith(prefix):
                fn = fn[len(prefix):].strip()
                break
        if len(fn) > 3 and fn != str(gid).lower():
            by_name.setdefault(fn, []).append(gid)
    for fn, ids in by_name.items():
        for other in ids[1:]:
            add(ids[0], other, f"same full name '{fn}'")
    return found


def advisory_report(nodes: List[Dict], edges: List[Dict], phenotype_id,
                    net_dir: Path, paths: ModelPaths) -> Dict[str, Any]:
    """The report-only lines (contract §3.5): guidance, never blocking. ``phenotype_id`` is
    one trait or the list of a merged network's traits; activators are counted per trait."""
    traits = sorted(_trait_set(phenotype_id))
    per_trait = {t: {e.get("source") for e in edges
                     if e.get("target") == t and _sign_of(e.get("sign")) > 0} for t in traits}
    activators = max(per_trait.values(), key=len, default=set())
    targets = {e.get("target") for e in edges}
    source_ids = {n.get("id") for n in nodes if n.get("id") not in targets}
    sources = len(source_ids)
    share = round(100.0 * sources / len(nodes), 1) if nodes else 0.0
    # The ceiling counts only untested sources: a source a shown test perturbs has a test
    # behind it (PIPELINE_REFERENCE -> Source-node share).
    import builder_tests                                     # noqa: E402 (heavy import, here only)
    tested = source_ids & builder_tests.tested_nodes(str(net_dir), nodes)
    untested_share = round(100.0 * (sources - len(tested)) / len(nodes), 1) if nodes else 0.0
    changed = modified_after_refinement(net_dir)
    notes: List[str] = []
    for t, acts in per_trait.items():
        if len(acts) > 5:
            name = "phenotype node" if len(per_trait) == 1 else f"phenotype node {t}"
            notes.append(f"{name} has {len(acts)} activators - guidance: at most 5; more "
                         f"direct inputs do not weaken one another in the ODE, but are often a flat "
                         f"knowledge-graph layer: route them through curated intermediates where those "
                         f"exist — BUILDER_AGENT.md §10")
    if untested_share > 60:
        notes.append(f"untested source nodes are {untested_share}% of all nodes - above the 60% "
                     f"ceiling — PIPELINE_REFERENCE Source-node share")
    if isinstance(changed, list) and changed:
        notes.append(f"{', '.join(changed)} changed after refinement started — network/, "
                     f"the reconciled tests and the iteration_0 snapshots are read-only once "
                     f"refinement starts")
    import loop_gain                                         # noqa: E402
    signed = [(e.get("source"), e.get("target"), 1 if _sign_of(e.get("sign")) > 0 else -1)
              for e in edges if e.get("source") and e.get("target")]
    positive_loops = [l for l in loop_gain.simple_loops(signed) if l["positive"]]
    if positive_loops:
        notes.append(f"{len(positive_loops)} positive feedback loop(s) (an even number of inhibitions; "
                     f"mutual inhibition is one): the log-linear ODE cannot solve them at K=1, n=2 and "
                     f"they constrain its K, n — break each at its return edge "
                     f"(BUILDER_AGENT.md §10, Trap 1)")
    redundant = possible_redundant_nodes(nodes, net_dir)
    if redundant:
        notes.append(f"{len(redundant)} pair(s) of gene nodes may represent overlapping loci or mechanisms: "
                     f"review identity, functional conservation and focal-species relevance before "
                     f"merging or retaining them (BUILDER_AGENT.md §9.1)")
    return {"phenotype_in_degree": len(activators), "positive_loops": positive_loops,
            "possible_redundant_nodes": redundant,
            "source_share": share,
            "source_nodes": sources, "tested_source_nodes": len(tested),
            "untested_source_share": untested_share, "encoding_flags": encoding_flag_counts(paths.tests),
            "modified_after_refinement": changed, "notes": notes}


def _sign_of(v: Any) -> int:
    try:
        return 1 if int(v or 0) >= 0 else -1
    except (TypeError, ValueError):
        return 1


def _paths_for(network_path: Path, net_dir: Optional[Path]) -> ModelPaths:
    """The model a bare network path belongs to: refinement/iteration_N/<file> is that
    iteration, anything else the baseline of its run folder."""
    p = Path(network_path)
    m = re.fullmatch(r"iteration_(\d+)", p.parent.name)
    if m and p.parent.parent.name == "refinement":
        return best_model.iteration_paths(net_dir or p.parent.parent.parent, int(m.group(1)))
    return best_model.baseline_paths(net_dir or p.parent.parent)


# ---------------------------------------------------------------------------
# Check 9: direct phenotype edges of molecular nodes that also have a mediated route
# ---------------------------------------------------------------------------

ROUTE_MAX_DEPTH = 10          # edges; longer routes are not searched
ROUTE_MAX_STEPS = 200_000     # DFS steps per node, a guard against path explosion


def _route_signs(start: str, target_id: str, out_adj: Dict[str, List[Tuple[str, int]]]
                 ) -> Dict[int, List[str]]:
    """Net sign -> one simple path from ``start`` to ``target_id`` through at least one other
    node (the direct edge start -> target is not a route)."""
    found: Dict[int, List[str]] = {}
    steps = 0
    stack = [(t, x, [start, t]) for t, x in out_adj.get(start, []) if t != target_id]
    while stack and len(found) < 2 and steps < ROUTE_MAX_STEPS:
        node, sign, path = stack.pop()
        steps += 1
        for t, x in out_adj.get(node, []):
            if t == target_id:
                found.setdefault(sign * x, path + [t])
            elif t not in path and len(path) < ROUTE_MAX_DEPTH:
                stack.append((t, sign * x, path + [t]))
    return found


def check_direct_phenotype_edges(nodes: List[Dict], edges: List[Dict], phenotype_id,
                                 blocking: bool = True) -> Dict[str, Any]:
    """Check 9. A molecular node (CONCRETE_TYPES) with an edge straight into the phenotype that
    also reaches it through other nodes with the same net sign: the direct edge is redundant and
    restates the node's tests (the BUILDER removes it). Opposite-sign routes only: kept and
    reported. Blocks on the baseline; on a refinement iteration it reports only.

    For each PROCESS node it also reports, never blocking, a molecular node's direct edge into it
    whose other routes into that node all have the opposite sign (``process_conflicts``): a
    knockout of the shared upstream node is then predicted by whichever route has the larger
    summed share at the chosen K, n (BUILDER_AGENT.md §9.4). A same-sign route
    into a PROCESS node is not flagged: the direct gene -> process edge is the detail kept."""
    traits = _trait_set(phenotype_id)      # a merged network has several; each is checked alone
    types = {n.get("id"): light_io.normalise_node_type(n.get("type", "")) for n in nodes}
    processes = {nid for nid, ty in types.items() if ty == "PROCESS"}
    out_adj: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
    for e in edges:
        out_adj[e.get("source")].append((e.get("target"), _sign_of(e.get("sign"))))
    redundant, opposite, process_conflicts = [], [], []
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if types.get(s) not in CONCRETE_TYPES:
            continue
        sign = _sign_of(e.get("sign"))
        if t in traits:
            routes = _route_signs(s, t, out_adj)
            row = {"edge_id": e.get("edge_id", ""), "source": s, "sign": sign}
            if sign in routes:
                redundant.append({**row, "route": routes[sign]})
            elif routes:
                opposite.append({**row, "route": next(iter(routes.values()))})
        elif t in processes:
            routes = _route_signs(s, t, out_adj)
            if routes and sign not in routes:
                process_conflicts.append({"edge_id": e.get("edge_id", ""), "source": s, "target": t,
                                          "sign": sign, "route": next(iter(routes.values()))})
    return {"redundant": redundant, "opposite_sign": opposite, "process_conflicts": process_conflicts,
            "blocking": blocking, "passed": not (blocking and redundant)}


# ---------------------------------------------------------------------------
# Check 1: Connectivity (backward BFS from phenotype)
# ---------------------------------------------------------------------------

def check_connectivity(
    nodes: List[Dict], edges: List[Dict], phenotype_id,
) -> Tuple[Set[str], List[Dict]]:
    """Return (reachable_set, floating_edges).

    reachable_set = nodes that can reach the phenotype via a directed path. In a merged network
    ``phenotype_id`` is the list of traits and reaching any one of them counts.
    floating_edges = edges whose source is not in the reachable set.
    """
    # Build reverse adjacency: target -> [sources]
    reverse_adj: Dict[str, List[str]] = {}
    for e in edges:
        reverse_adj.setdefault(e["target"], []).append(e["source"])

    # BFS from phenotype along reverse edges
    reachable: Set[str] = _trait_set(phenotype_id)
    queue: deque = deque(reachable)
    while queue:
        node = queue.popleft()
        for src in reverse_adj.get(node, []):
            if src not in reachable:
                reachable.add(src)
                queue.append(src)

    # Floating edges: src not in reachable OR target not in reachable
    floating_edges = [
        e for e in edges
        if e["source"] not in reachable or e["target"] not in reachable
    ]

    return reachable, floating_edges


# ---------------------------------------------------------------------------
# Check 4: is_source flag correctness
# ---------------------------------------------------------------------------

def check_is_source(nodes: List[Dict], edges: List[Dict]) -> List[Dict]:
    """Return nodes with mismatched is_source flag.

    A node should have is_source=true iff it has no incoming edges.
    Each returned dict has: node_id, has_incoming, declared_flag, should_be.
    """
    incoming_count: Dict[str, int] = {}
    for e in edges:
        incoming_count[e["target"]] = incoming_count.get(e["target"], 0) + 1

    mismatches = []
    for n in nodes:
        nid = n["id"]
        has_incoming = incoming_count.get(nid, 0) > 0
        declared = bool(n.get("is_source", False))
        should_be = not has_incoming
        if declared != should_be:
            mismatches.append({
                "node_id": nid,
                "type": n.get("type", ""),
                "has_incoming": has_incoming,
                "declared_flag": declared,
                "should_be": should_be,
            })
    return mismatches


# ---------------------------------------------------------------------------
# Audit runner
# ---------------------------------------------------------------------------

def audit_network(network_path: Path, net_dir: Optional[Path] = None,
                  paths: Optional[ModelPaths] = None,
                  check_quotes: bool = False) -> Dict[str, Any]:
    """Run every check in CHECK_KEYS (plus the advisory lines) on ``network_path`` and
    return a structured report. ``paths`` is the model being audited (default: inferred
    from the path, see _paths_for); data/ is read from ``net_dir`` (default: paths.net_dir)."""
    if paths is None:
        paths = _paths_for(Path(network_path), Path(net_dir) if net_dir else None)
    net_dir = Path(net_dir) if net_dir else paths.net_dir
    net = light_io.load(str(network_path))

    nodes = net.get("nodes", [])
    edges = net.get("edges", [])
    metadata = net.get("metadata", {})

    # Phenotype identification
    phenotype_nodes = [n for n in nodes if n.get("type") == "PHENOTYPE"]
    phenotype_id_from_meta = metadata.get("phenotype_node")

    # Check 5: phenotype sanity
    phenotype_issues: List[str] = []
    phenotype_id = None
    trait_ids: List[str] = []
    if len(phenotype_nodes) == 0:
        phenotype_issues.append("No PHENOTYPE-typed node found")
    elif isinstance(metadata.get("phenotype_nodes"), list) and len(metadata["phenotype_nodes"]) >= 2:
        # A merged network (merge_networks.py) lists its traits; exactly those are allowed.
        listed = metadata["phenotype_nodes"]
        found = [n["id"] for n in phenotype_nodes]
        unlisted = [i for i in found if i not in listed]
        absent = [i for i in listed if i not in found]
        if unlisted:
            phenotype_issues.append(f"PHENOTYPE-typed node(s) {unlisted} not in "
                                    f"metadata.phenotype_nodes {listed}")
        if absent:
            phenotype_issues.append(f"metadata.phenotype_nodes lists {absent}, which "
                                    f"are not PHENOTYPE-typed nodes")
        # The later checks take every listed trait that exists; a listed trait that is absent
        # is the check 5 failure above, and the others are still checked.
        trait_ids = [i for i in listed if i in found]
        phenotype_id = trait_ids[0] if trait_ids else None
    elif len(phenotype_nodes) > 1:
        phenotype_issues.append(
            f"Multiple PHENOTYPE-typed nodes: "
            f"{[n['id'] for n in phenotype_nodes]}"
        )
    else:
        phenotype_id = phenotype_nodes[0]["id"]
        trait_ids = [phenotype_id]
        if phenotype_id_from_meta and phenotype_id_from_meta != phenotype_id:
            phenotype_issues.append(
                f"metadata.phenotype_node ({phenotype_id_from_meta!r}) "
                f"does not match PHENOTYPE-typed node ({phenotype_id!r})"
            )
    # Phenotype orientation (addendum P5): the node Step 1 fixed, named as a quantity.
    step1_node = step1_phenotype_node(net_dir)
    if phenotype_id:
        # a merged network has no single Step 1 trait to compare with
        if step1_node and len(trait_ids) == 1 and step1_node != phenotype_id:
            phenotype_issues.append(f"phenotype node '{phenotype_id}' differs from Step 1 "
                                    f"phenotype_node '{step1_node}'")
        for tid in trait_ids:
            if any(tid.lower().startswith(p.lower()) for p in NEGATED_PREFIXES):
                phenotype_issues.append(f"phenotype node '{tid}' is a negated or "
                                        f"directional name; name the quantity (see "
                                        f"PIPELINE_REFERENCE Node naming)")

    # Check 1: connectivity (requires phenotype)
    reachable: Set[str] = set()
    floating_edges: List[Dict] = []
    floating_nodes: List[Dict] = []
    if phenotype_id:
        reachable, floating_edges = check_connectivity(nodes, edges, trait_ids)
        floating_nodes = [n for n in nodes if n["id"] not in reachable]

    # Check 2: DOI presence AND shape.
    # Presence alone caught nothing: every DOI in every built network is non-empty,
    # so this check passed on all of them, wrong ones included. Shape catches typos;
    # whether the paper actually says what the edge claims is check 6's job, because
    # only reading the paper can answer that.
    edges_missing_doi = [e for e in edges if not light_io.get_doi(e)]
    edges_malformed_doi = [e for e in edges
                           if light_io.get_doi(e) and not DOI_RE.match(light_io.get_doi(e))]

    # Check 6: evidence — is every claim grounded in a paper we actually read?
    evidence_report = check_evidence(net_dir, edges, nodes)

    # Check 3: naming conventions + casing consistency
    naming_violations = []
    for n in nodes:
        ntype = light_io.normalise_node_type(n.get("type", ""))
        rx = NAMING_REGEX.get(ntype)
        if rx and not rx.match(n["id"]):
            naming_violations.append({
                "node_id": n["id"],
                "type": ntype,
                "expected_pattern": rx.pattern,
            })
    casing_conflicts = find_casing_conflicts(nodes)

    # Check 4: is_source correctness
    source_mismatches = check_is_source(nodes, edges)

    # Check 7: raw perturbation dataset unchanged since Step 1.6
    raw_checksum_report = check_raw_checksum(net_dir)

    # Advisory (not a numbered check, never affects the exit code): flash_p_version
    # consistency across every output file in this network — see check_version_consistency.
    version_report = check_version_consistency(net_dir)

    return {
        "network_path": str(network_path),
        "net_dir": str(net_dir),
        "audited": paths.label,
        "tests_from_baseline": paths.tests_from_baseline,
        "total_nodes": len(nodes),
        "total_edges": len(edges),
        "phenotype_id": phenotype_id,
        "check_1_connectivity": {
            "reachable_count": len(reachable),
            "floating_nodes": floating_nodes,
            "floating_edges": floating_edges,
            "passed": len(floating_nodes) == 0,
        },
        "check_2_doi": {
            "missing_count": len(edges_missing_doi),
            "malformed_count": len(edges_malformed_doi),
            "edges": edges_missing_doi,
            "malformed": edges_malformed_doi,
            "passed": len(edges_missing_doi) == 0 and len(edges_malformed_doi) == 0,
        },
        "check_6_evidence": evidence_report,
        "check_3_naming": {
            "violation_count": len(naming_violations),
            "violations": naming_violations,
            "casing_conflicts": casing_conflicts,
            "passed": len(naming_violations) == 0 and len(casing_conflicts) == 0,
        },
        "check_4_is_source": {
            "mismatch_count": len(source_mismatches),
            "mismatches": source_mismatches,
            "passed": len(source_mismatches) == 0,
        },
        "check_5_phenotype": {
            "issue_count": len(phenotype_issues),
            "issues": phenotype_issues,
            "phenotype_count": len(phenotype_nodes),
            "step1_phenotype_node": step1_node,
            "passed": len(phenotype_issues) == 0,
        },
        "check_7_raw_checksum": raw_checksum_report,
        "check_8_relabels": check_relabels(net_dir, paths, check_quotes=check_quotes),
        # The baseline is the BUILDER's; a refinement iteration may keep a direct edge it added.
        "check_9_direct_edges": check_direct_phenotype_edges(
            nodes, edges, trait_ids, blocking=not paths.iteration),
        "advisory": advisory_report(nodes, edges, trait_ids, net_dir, paths),
        "advisory_version_consistency": version_report,
    }


def check_version_consistency(network_dir: Path) -> Dict[str, Any]:
    """WARNING-only, non-blocking: every output JSON's metadata.flash_p_version in this
    network folder should agree. A network re-touched across pipeline versions can
    legitimately span two values, but when it does, someone should look — this is the
    drift already observed in practice (e.g. pipeline_manifest.json stuck at an older
    value while network/network.json had moved on). Deliberately excluded from the
    blocking pass/fail checks 1-5 and from --fix; version drift needs a human decision,
    not an auto-repair, and shouldn't fail CI-style exit-code use of this script.
    """
    # Guard: only scan real Flash-P network folders (identified by a network/ or data/
    # subdir). Without this, a shallow/synthetic path (e.g. from _self_test's tempdir,
    # which is only one level deep) would resolve network_dir one level too high and
    # rglob an unrelated directory tree.
    if not (network_dir / "network").is_dir() and not (network_dir / "data").is_dir():
        return {"distinct_versions": [], "by_version": {}, "passed": True}

    seen: Dict[str, List[str]] = {}
    for jf in sorted(network_dir.rglob("*.json")):
        try:
            d = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue  # not JSON (e.g. TOON-format tabular data saved with a .json extension)
        if not isinstance(d, dict):
            continue  # e.g. steady-state dumps, which are top-level JSON arrays
        meta = d.get("metadata")
        v = meta.get("flash_p_version") if isinstance(meta, dict) else None
        if v:
            seen.setdefault(v, []).append(str(jf.relative_to(network_dir)))
    return {
        "distinct_versions": sorted(seen),
        "by_version": seen,
        "passed": len(seen) <= 1,
    }


# ---------------------------------------------------------------------------
# Auto-fix
# ---------------------------------------------------------------------------

def fix_network(network_path: Path, report: Dict, backup: bool) -> List[str]:
    """Apply safe fixes (connectivity, is_source) to network.json.

    Returns list of fix descriptions. Does NOT touch DOI, naming, or
    phenotype issues (those need human judgment).
    """
    net = light_io.load(str(network_path))

    fixes_applied: List[str] = []

    # Fix 1: remove floating nodes and their edges
    floating = report["check_1_connectivity"]["floating_nodes"]
    if floating:
        floating_ids = {n["id"] for n in floating}
        original_node_count = len(net["nodes"])
        original_edge_count = len(net["edges"])

        net["nodes"] = [n for n in net["nodes"] if n["id"] not in floating_ids]
        net["edges"] = [
            e for e in net["edges"]
            if e["source"] not in floating_ids and e["target"] not in floating_ids
        ]

        removed_nodes = original_node_count - len(net["nodes"])
        removed_edges = original_edge_count - len(net["edges"])
        fixes_applied.append(
            f"Removed {removed_nodes} floating nodes: {sorted(floating_ids)} "
            f"(and {removed_edges} incident edges)"
        )

    # Fix 4: correct is_source flags
    mismatches = report["check_4_is_source"]["mismatches"]
    if mismatches:
        by_id = {m["node_id"]: m for m in mismatches}
        for n in net["nodes"]:
            if n["id"] in by_id:
                n["is_source"] = by_id[n["id"]]["should_be"]
        fixes_applied.append(
            f"Corrected is_source on {len(mismatches)} nodes: "
            f"{[m['node_id'] for m in mismatches]}"
        )

    # Update metadata totals
    if fixes_applied and "metadata" in net:
        net["metadata"]["total_nodes"] = len(net["nodes"])
        net["metadata"]["total_edges"] = len(net["edges"])
        sources = sum(1 for n in net["nodes"] if n.get("is_source"))
        net["metadata"]["source_nodes"] = sources
        if len(net["nodes"]) > 0:
            net["metadata"]["source_percentage"] = round(
                sources / len(net["nodes"]) * 100, 1
            )

    # Backup + write
    if fixes_applied:
        if backup:
            backup_path = network_path.with_suffix(".json.before_filter")
            shutil.copy2(network_path, backup_path)
            fixes_applied.append(f"Backup saved: {backup_path.name}")
        # M1: normalise doi:-prefixed / URL-form DOIs before the slim schema
        # validates them — a kept edge's DOI may never have gone through
        # verify_evidence.py's own bare_doi normalisation. A DOI that still
        # doesn't parse (no 10.xxxx/yyy shape at all) is left as-is so the
        # ValidationError below still catches it, rather than silently blanking
        # a citation.
        for e in net.get("edges", []):
            raw = e.get("doi") or ""
            if raw:
                cleaned = bare_doi(raw)
                if cleaned:
                    e["doi"] = cleaned
        # Short-key JSON through the slim schema — the same form BUILDER writes. The
        # old json.dump of the expanded dict left long keys (source/target/effect/
        # evidence) that later readers do not expect (survey N1).
        try:
            light_io.dump_slim(str(network_path), net, "network")
        except ValidationError as exc:
            raise SystemExit(
                "fix check 2 DOI issues first — network.json still has a DOI the "
                f"schema rejects even after normalising doi:/URL forms:\n{exc}"
            ) from None
        fixes_applied.append(EQUATION_REGEN_WARNING)

    return fixes_applied


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------

def render_report(report: Dict, fix_mode: bool = False) -> str:
    lines: List[str] = []
    net_dir = Path(report.get("net_dir") or Path(report["network_path"]).parent.parent)
    n_checks = len(CHECK_KEYS)
    lines.append(f"=== Network Structure Audit: {net_dir.name} ===")
    try:
        shown = Path(report["network_path"]).resolve().relative_to(net_dir.resolve())
    except ValueError:
        shown = Path(report["network_path"])
    lines.append(f"Audited: {report.get('audited', 'baseline')}  ({shown})")
    if report.get("tests_from_baseline"):
        lines.append("Note: " + best_model.TESTS_FROM_BASELINE_NOTE.format(
            label=report.get("audited", "")))
    lines.append(
        f"Total nodes: {report['total_nodes']}  |  "
        f"Total edges: {report['total_edges']}  |  "
        f"Phenotype: {report['phenotype_id']}"
    )
    lines.append("")

    # Check 1
    c1 = report["check_1_connectivity"]
    lines.append(f"[1/{n_checks}] Connectivity (BFS from phenotype)")
    if c1["passed"]:
        lines.append(f"  PASS - all {c1['reachable_count']} nodes reach the phenotype")
    else:
        lines.append(
            f"  FLOATING: {len(c1['floating_nodes'])} nodes, "
            f"{len(c1['floating_edges'])} edges"
        )
        for n in c1["floating_nodes"]:
            lines.append(f"    - {n['id']:30s} ({n.get('type', '')})")
        for e in c1["floating_edges"]:
            lines.append(f"      edge: {e['source']} -> {e['target']} "
                         f"(sign={e.get('sign', '?')})")
        if fix_mode:
            lines.append("  -> --fix removed these")
        else:
            lines.append("  -> --fix would remove these")

    # Check 2
    c2 = report["check_2_doi"]
    lines.append("")
    lines.append(f"[2/{n_checks}] DOI presence and shape")
    if c2["passed"]:
        lines.append(f"  PASS - all {report['total_edges']} edges carry a well-formed DOI")
    else:
        if c2["missing_count"]:
            lines.append(f"  MISSING DOIs: {c2['missing_count']} edges")
            for e in c2["edges"][:10]:
                lines.append(f"    - {e.get('source')} -> {e.get('target')} "
                             f"(edge_id={e.get('edge_id', '?')})")
            if c2["missing_count"] > 10:
                lines.append(f"    ... and {c2['missing_count'] - 10} more")
        if c2.get("malformed_count"):
            lines.append(f"  MALFORMED DOIs: {c2['malformed_count']} edges "
                         f"(expected the bare form 10.xxxx/suffix)")
            for e in c2["malformed"][:10]:
                lines.append(f"    - {e.get('source')} -> {e.get('target')}: "
                             f"{light_io.get_doi(e)[:60]!r}")
        lines.append("  -> NOT auto-fixable (needs re-curation)")
        lines.append("  Note: a well-formed DOI can still be the wrong paper — see check 6.")

    # Check 3
    c3 = report["check_3_naming"]
    lines.append("")
    lines.append(f"[3/{n_checks}] Node naming conventions")
    if c3["passed"]:
        lines.append(f"  PASS - all {report['total_nodes']} node names "
                     f"match type-specific regex, casing consistent")
    else:
        if c3["violation_count"]:
            lines.append(f"  VIOLATIONS: {c3['violation_count']}")
            for v in c3["violations"]:
                lines.append(
                    f"    - {v['node_id']:30s} ({v['type']:15s}) "
                    f"expected pattern: {v['expected_pattern']}"
                )
        if c3.get("casing_conflicts"):
            lines.append(f"  CASING CONFLICTS: {len(c3['casing_conflicts'])} symbol(s) "
                         f"spelled in more than one casing")
            for group in c3["casing_conflicts"]:
                lines.append(f"    - {' / '.join(group)}")
        lines.append("  -> NOT auto-fixable (renaming needs human judgment)")

    # Check 4
    c4 = report["check_4_is_source"]
    lines.append("")
    lines.append(f"[4/{n_checks}] is_source flag correctness")
    if c4["passed"]:
        lines.append("  PASS - all is_source flags consistent with edge structure")
    else:
        lines.append(f"  MISMATCHES: {c4['mismatch_count']}")
        for m in c4["mismatches"]:
            lines.append(
                f"    - {m['node_id']:30s} ({m['type']:15s}) "
                f"declared={m['declared_flag']}, should_be={m['should_be']} "
                f"(has_incoming={m['has_incoming']})"
            )
        if fix_mode:
            lines.append("  -> --fix corrected these")
        else:
            lines.append("  -> --fix would correct these")

    # Check 5
    c5 = report["check_5_phenotype"]
    lines.append("")
    lines.append(f"[5/{n_checks}] Phenotype node sanity")
    if c5["passed"]:
        lines.append(
            f"  PASS - exactly 1 PHENOTYPE node "
            f"matching metadata.phenotype_node"
        )
        if c5.get("step1_phenotype_node"):
            lines.append(f"  PASS - matches Step 1 phenotype_node "
                         f"{c5['step1_phenotype_node']!r}")
        else:
            lines.append("  SKIPPED - Step 1 phenotype_node comparison (not recorded in "
                         "data/perturbation_dataset.json)")
    else:
        for issue in c5["issues"]:
            lines.append(f"  ISSUE: {issue}")
        lines.append("  -> NOT auto-fixable (needs manual metadata correction)")

    # Check 6
    c6 = report["check_6_evidence"]
    lines.append("")
    lines.append(f"[6/{n_checks}] Evidence grounding (blocks only on concrete ungrounded edges, "
                 "edges with no evidence record and uncurated composite members)")
    if c6.get("members_not_curated"):
        lines.append(f"  BLOCKING: {len(c6['members_not_curated'])} composite member(s) "
                     f"not in data/curated_edges.json")
        for m in c6["members_not_curated"][:10]:
            lines.append(f"    - {m['node']}: {m['member']}")
    elif c6.get("members_message"):
        lines.append(f"  reported: {c6['members_message']}")
    if not c6.get("present"):
        lines.append(f"  NOT CHECKED - {c6.get('message', '')}")
    elif "counts" not in c6:
        lines.append(f"  ERROR - {c6.get('message', '')}")
    else:
        cc, pc = c6["counts"], c6["pert_counts"]
        lines.append(f"  {'PASS' if c6['passed'] else 'FAIL'} - EDGES: {c6['grounded']}/"
                     f"{c6['total_edges']} grounded ({c6['grounded_pct']}%)  "
                     f"[co-mentioned {cc.get(CO_MENTIONED, 0)}, "
                     f"substituted {cc.get(SUBSTITUTED, 0)}, database {cc.get(DATABASE, 0)}, "
                     f"ungrounded {cc.get(UNGROUNDED, 0)}]")
        lines.append(f"  {c6['papers']} papers cited, {c6['papers_with_fulltext']} with "
                     f"open-access full text")
        if c6["blocking"]:
            lines.append(f"  BLOCKING: {len(c6['blocking'])} ungrounded edge(s) between two "
                         f"concrete nodes (gene/complex/hormone/metabolite/RNA)")
            for e in c6["blocking"][:10]:
                lines.append(f"    - {e['source']} -> {e['target']}: {e['reason'][:72]}")
            if len(c6["blocking"]) > 10:
                lines.append(f"    ... and {len(c6['blocking']) - 10} more")
        if c6["unchecked"]:
            lines.append(f"  BLOCKING: {len(c6['unchecked'])} edge(s) NOT IN evidence.json — "
                         f"the network changed after the evidence check ran; re-run "
                         f"it on the new claims (Agent/REFINEMENT_AGENT.md rule 8)")
            for e in c6["unchecked"][:10]:
                lines.append(f"    - {e['source']} -> {e['target']}")
        reported = [e for e in c6["ungrounded"] if e not in c6["blocking"]]
        if reported:
            lines.append(f"  reported: {len(reported)} ungrounded edge(s) touching a process, "
                         f"environment or phenotype node")
            for e in reported[:6]:
                lines.append(f"    - {e['source']} -> {e['target']}: {e['reason'][:72]}")
            if len(reported) > 6:
                lines.append(f"    ... and {len(reported) - 6} more")
        if c6.get("database"):
            lines.append(f"  reported: {len(c6['database'])} edge(s) grounded by KEGG reactions "
                         f"(database)")
            for e in c6["database"][:10]:
                lines.append(f"    - {e['source']} -> {e['target']}: {e['reason'][:72]}")
            if len(c6["database"]) > 10:
                lines.append(f"    ... and {len(c6['database']) - 10} more")
        if cc.get(SUBSTITUTED):
            lines.append(f"  reported: {cc[SUBSTITUTED]} edge(s) cite a substituted DOI "
                         f"(not counted as grounded)")
        if c6.get("composite_matches"):
            lines.append(f"  reported: {len(c6['composite_matches'])} composite edge(s) "
                         f"matched through a member")
            for m in c6["composite_matches"][:10]:
                lines.append(f"    - {m['source']} -> {m['target']} via {m['via_source']} -> "
                             f"{m['via_target']} ({m['status']})")
        lines.append(f"  TESTS (reported only): {c6['pert_grounded']}/{c6['pert_total']} "
                     f"grounded ({c6['pert_grounded_pct']}%)  "
                     f"[co-mentioned {pc.get(CO_MENTIONED, 0)}, "
                     f"substituted {pc.get(SUBSTITUTED, 0)}, database {pc.get(DATABASE, 0)}, "
                     f"ungrounded {pc.get(UNGROUNDED, 0)}]")
        for p in c6["pert_ungrounded"][:6]:
            lines.append(f"    - {p['id']} {p['gene']} {p['pt']} -> {p['ed']}: {p['reason'][:56]}")
        if len(c6["pert_ungrounded"]) > 6:
            lines.append(f"    ... and {len(c6['pert_ungrounded']) - 6} more")
        if not c6["passed"]:
            lines.append("  -> NOT auto-fixable (drop the edge, find a paper that names both "
                         "nodes, curate the missing member, or re-run Step 1.6 on the new "
                         "claims)")

    # Check 7
    c7 = report["check_7_raw_checksum"]
    lines.append("")
    lines.append(f"[7/{n_checks}] Raw perturbation dataset unchanged since Step 1.6")
    if not c7["checked"]:
        lines.append(f"  SKIPPED - {c7['message']}")
    elif c7["passed"]:
        lines.append("  PASS - data/perturbation_dataset.json matches the checksum "
                     "recorded by Step 1.6")
    else:
        lines.append(f"  FAIL - {c7['message']}")
        lines.append("  -> NOT auto-fixable: the raw dataset is read-only after Step 1.6; "
                     "restore it, or re-run Step 1.6 if the change was deliberate")

    # Check 8
    c8 = report["check_8_relabels"]
    lines.append("")
    lines.append(f"[8/{n_checks}] Relabel quote gate (label changes and exclusions made by "
                 f"refinement; duplicate flags)")
    unverified = c8.get("unverified_duplicate_flags") or []
    if c8.get("skipped") and unverified:
        lines.append(f"  FAIL - relabels not checked ({c8['skipped']})")
    elif c8.get("skipped"):
        lines.append(f"  SKIPPED - {c8['skipped']}")
    else:
        lines.append(f"  {'PASS' if c8['passed'] else 'FAIL'} - {c8['relabels']} relabel(s), "
                     f"{c8['gated']} with a DOI and quote; {c8['excluded']} exclusion(s)")
        if c8["unquoted_relabels"]:
            lines.append(f"  BLOCKING: {len(c8['unquoted_relabels'])} relabelled test(s) with no "
                         f"fix carrying its test_id, a DOI and a quote")
            for r in c8["unquoted_relabels"][:10]:
                lines.append(f"    - {r['id']}: {r['ed0']} -> {r['ed']}")
        if c8["exclusions_without_reason"]:
            lines.append(f"  BLOCKING: {len(c8['exclusions_without_reason'])} test_exclusion "
                         f"fix(es) without a reason or test_id")
            for x in c8["exclusions_without_reason"]:
                lines.append(f"    - iteration {x['iteration']}: {x['test_id'] or '(no test_id)'}")
        if c8.get("removed_without_exclusion"):
            lines.append(f"  BLOCKING: {len(c8['removed_without_exclusion'])} test(s) present in "
                         f"iteration_0 but missing here with no test_exclusion fix and reason")
            for x in c8["removed_without_exclusion"][:10]:
                lines.append(f"    - {x['id']}")
        if c8.get("message"):
            lines.append(f"  {'BLOCKING' if c8.get('missing_tests_snapshot') else 'reported'}: "
                         f"{c8['message']}")
        if c8.get("added_during_refinement"):
            added = c8["added_during_refinement"]
            lines.append(f"  reported: {len(added)} test(s) added during refinement: "
                         + ", ".join(f"{a['id']} ({'in' if a['in_raw_dataset'] else 'not in'} "
                                     f"data/perturbation_dataset.json)" for a in added[:10]))
        if c8["relabels_without_ed0"]:
            lines.append(f"  reported: {len(c8['relabels_without_ed0'])} relabel(s) found by "
                         f"comparison with iteration_0 (no ed0 kept): "
                         f"{', '.join(c8['relabels_without_ed0'][:10])}")
        qc = c8["quote_checks"]
        if isinstance(qc, str):
            lines.append(f"  quote lookup: {qc}")
        else:
            lines.append(f"  quote lookup (information only): {len(qc)} quote(s)")
            for q in qc:
                ok = {True: "direction ok", False: "direction differs", None: "direction n/a"}
                lines.append(f"    - {q['id']} {q['doi']}: {q['outcome'] or 'no quote'} "
                             f"({ok.get(q.get('direction_ok'), 'direction n/a')})")
    if unverified:
        lines.append(f"  BLOCKING: {len(unverified)} duplicate_of flag(s) the encoding checklist "
                     f"would not set (the validators ignore them and score the test)")
        for u in unverified[:20]:
            lines.append(f"    - {u['id']} claims duplicate_of:{u['claims']}")
        if len(unverified) > 20:
            lines.append(f"    ... and {len(unverified) - 20} more")
        lines.append("  -> re-run encoding_checklist.py (it recomputes duplicate_of:); never write "
                     "the flag by hand")
    if (c8.get("unquoted_relabels") or c8.get("exclusions_without_reason")
            or c8.get("removed_without_exclusion") or c8.get("missing_tests_snapshot")):
        lines.append("  -> NOT auto-fixable: add a test_relabel fix with test_id, doi and a "
                     "verbatim quote, or exclude the test (test_exclusion with a reason)")

    # Check 9
    c9 = report["check_9_direct_edges"]
    lines.append("")
    lines.append(f"[9/{n_checks}] Direct phenotype edges (a molecular node that also reaches the "
                 f"phenotype through other nodes with the same sign)")
    red, opp = c9["redundant"], c9["opposite_sign"]
    route = lambda r: " -> ".join(r["route"])          # noqa: E731
    if not red:
        lines.append(f"  PASS - no redundant direct edge")
    elif c9["blocking"]:
        lines.append(f"  FAIL - {len(red)} direct edge(s) to remove (the node keeps its route)")
    else:
        lines.append(f"  PASS - reported only on a refinement iteration: {len(red)} direct edge(s) "
                     f"with a same-sign route")
    for r in red[:40]:
        lines.append(f"    - {r['source']} -> phenotype ({'+' if r['sign'] > 0 else '-'}), "
                     f"also via {route(r)}")
    if len(red) > 40:
        lines.append(f"    ... and {len(red) - 40} more")
    if opp:
        lines.append(f"  reported: {len(opp)} direct edge(s) whose only other route has the "
                     f"opposite sign (kept; a wiring conflict to resolve)")
        for r in opp[:20]:
            lines.append(f"    - {r['source']} -> phenotype ({'+' if r['sign'] > 0 else '-'}), "
                         f"opposite via {route(r)}")
    pc = c9.get("process_conflicts", [])
    if pc:
        lines.append(f"  reported: {len(pc)} direct edge(s) into a PROCESS node whose other routes into "
                     f"it all have the opposite sign (a wiring conflict to resolve, BUILDER_AGENT.md §9.4)")
        for r in pc[:20]:
            lines.append(f"    - {r['source']} -> {r['target']} ({'+' if r['sign'] > 0 else '-'}), "
                         f"opposite via {route(r)}")
        if len(pc) > 20:
            lines.append(f"    ... and {len(pc) - 20} more")
    if red and c9["blocking"]:
        lines.append("  -> remove each listed direct edge from network.json and regenerate the "
                     "equations (BUILDER_AGENT.md, check 9)")

    # Advisory only — not numbered checks, not counted in the result or exit code
    adv = report["advisory"]
    lines.append("")
    lines.append("Advisory (reported only; never affects the exit code)")
    lines.append(f"  phenotype activators: {adv['phenotype_in_degree']}")
    pl = adv.get("positive_loops", [])
    lines.append(f"  positive feedback loops: {len(pl)}")
    for l in pl[:20]:
        lines.append(f"    - {' -> '.join(l['nodes'] + [l['nodes'][0]])} "
                     f"({l['activations']} activation(s), {l['inhibitions']} inhibition(s))")
    if len(pl) > 20:
        lines.append(f"    ... and {len(pl) - 20} more")
    red = adv.get("possible_redundant_nodes", [])
    lines.append(f"  possible redundant gene nodes: {len(red)}")
    for r in red[:20]:
        lines.append(f"    - {r['node']} / {r['other']} ({r['why']})")
    lines.append(f"  source nodes: {adv['source_nodes']}/{report['total_nodes']} "
                 f"({adv['source_share']}%), {adv['tested_source_nodes']} of them tested; "
                 f"untested sources {adv['untested_source_share']}% of all nodes (the ceiling)")
    flags = {k: v for k, v in adv["encoding_flags"].items() if v}
    lines.append("  encoding flags: " + (", ".join(f"{k} {v}" for k, v in flags.items())
                                         if flags else "none"))
    changed = adv["modified_after_refinement"]
    lines.append("  files changed after refinement started: "
                 + (changed if isinstance(changed, str) else (", ".join(changed) or "none")))
    for note in adv["notes"]:
        lines.append(f"  NOTE: {note}")

    cv = report["advisory_version_consistency"]
    lines.append("")
    lines.append("[advisory] flash_p_version consistency across this network's output files")
    if cv["passed"]:
        v = cv["distinct_versions"][0] if cv["distinct_versions"] else "(none found)"
        lines.append(f"  OK - every output file agrees: {v}")
    else:
        lines.append(f"  WARNING: {len(cv['distinct_versions'])} distinct versions found "
                     f"across this network's output files")
        for v in cv["distinct_versions"]:
            files = cv["by_version"][v]
            lines.append(f"    - {v!r}: {len(files)} file(s), e.g. {files[0]}")
        lines.append("  -> not auto-fixable and not counted in the pass/fail result below; "
                     "re-run the step(s) that wrote the stale file(s) to refresh them")

    # Summary
    passed = sum(1 for k in CHECK_KEYS if report[k]["passed"])
    failed = len(CHECK_KEYS) - passed
    lines.append("")
    if failed == 0:
        lines.append(f"RESULT: ALL {len(CHECK_KEYS)} CHECKS PASSED  -  Exit code: 0")
    else:
        lines.append(f"RESULT: {failed} CHECK(S) FAILED  -  Exit code: 1")
        if not fix_mode and report.get("audited", "baseline") == "baseline":
            lines.append("Hint: run with --fix to auto-repair safely-fixable checks "
                         "(connectivity, is_source).")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description=f"FLASH-P network structure QA check: {len(CHECK_KEYS)} checks on the "
                    f"reported model (the best refinement iteration, else network/network.json)"
    )
    parser.add_argument("network_dir", type=str,
                        help="Path to a phenotype network directory "
                             "(expects network/network.json inside)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Report only, no writes (the default; ignored with --fix)")
    parser.add_argument("--fix", action="store_true",
                        help="Auto-repair safely-fixable checks "
                             "(connectivity, is_source)")
    parser.add_argument("--backup", action="store_true",
                        help="If --fix, save original as "
                             "network.json.before_filter before rewriting")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--iteration", type=int, default=None, metavar="N",
                        help="audit refinement/iteration_N instead of the reported model")
    target.add_argument("--baseline", action="store_true",
                        help="audit network/network.json even if refinement ran")
    parser.add_argument("--check-quotes", action="store_true",
                        help="check 8: look each relabel quote up in its paper (networked, "
                             "information only)")
    args = parser.parse_args()

    network_dir = Path(args.network_dir)
    if not network_dir.is_absolute():
        network_dir = Path.cwd() / network_dir
    # Default: the reported model (best refinement iteration, else the baseline).
    if args.baseline:
        paths = best_model.baseline_paths(network_dir)
    elif args.iteration is not None:
        paths = best_model.iteration_paths(network_dir, args.iteration)
    else:
        paths = best_model.best_model(network_dir)
    network_path = paths.network
    if not network_path.exists():
        print(f"Error: {network_path} not found (audited: {paths.label})", file=sys.stderr)
        return 2
    if args.fix and network_path.resolve() != best_model.baseline_paths(network_dir).network.resolve():
        print(f"Error: {FIX_SNAPSHOT_REFUSED} (audited: {paths.label}; pass --baseline "
              f"to repair network/network.json)", file=sys.stderr)
        return 2

    report = audit_network(network_path, network_dir, paths, check_quotes=args.check_quotes)

    # --fix wins over --dry-run (report-only is simply the default mode).
    if args.fix:
        # Only fix if there is something auto-fixable
        auto_fixable = (
            not report["check_1_connectivity"]["passed"]
            or not report["check_4_is_source"]["passed"]
        )
        if auto_fixable:
            fixes = fix_network(network_path, report, backup=args.backup)
            # Re-run audit after fix
            report = audit_network(network_path, network_dir, paths,
                                   check_quotes=args.check_quotes)
            print(render_report(report, fix_mode=True))
            print()
            print("--- Fixes applied ---")
            for f in fixes:
                print(f"  {f}")
        else:
            print(render_report(report, fix_mode=False))
            print()
            print("No auto-fixable issues found; --fix had nothing to do.")
    else:
        print(render_report(report, fix_mode=False))

    # Exit code: 0 if every check in CHECK_KEYS passes (after any fixes applied), 1 otherwise.
    return 0 if all(report[k]["passed"] for k in CHECK_KEYS) else 1


# ---------------------------------------------------------------------------
# Self-tests
# ---------------------------------------------------------------------------

def _self_test() -> None:
    """Run synthetic-network tests for the checks (check 8 is covered by the pytest suite)."""
    import tempfile

    def make_net(nodes: List[Dict], edges: List[Dict],
                 phenotype_in_meta: str | None = None) -> Dict:
        meta = {"phenotype": "test", "species": "synthetic"}
        if phenotype_in_meta:
            meta["phenotype_node"] = phenotype_in_meta
        return {"metadata": meta, "nodes": nodes, "edges": edges}

    def run_audit(net: Dict, evidence: Dict | None = None) -> Dict:
        # Mirror the real layout (<NET>/network/network.json + <NET>/data/), because
        # check 6 resolves evidence.json relative to the network file.
        with tempfile.TemporaryDirectory() as tmp:
            netdir = Path(tmp) / "Trait"
            (netdir / "network").mkdir(parents=True)
            (netdir / "data").mkdir()
            path = netdir / "network" / "network.json"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(net, f)
            if evidence is not None:
                with open(netdir / "data" / "evidence.json", "w", encoding="utf-8") as f:
                    json.dump(evidence, f)
            return audit_network(path)

    def evidence_for(edges: List[Dict], status: str = "verified") -> Dict:
        return {"summary": {"papers": len(edges), "papers_with_fulltext": 0},
                "papers": {}, "perturbations": [],
                "edges": [{"s": e["source"], "t": e["target"], "x": e["sign"],
                           "doi": light_io.get_doi(e), "evidence": "a real sentence from the paper",
                           "source_locator": "abstract", "verification": status,
                           "verification_reason": "" if status != "quarantine" else "not co-mentioned"}
                          for e in edges]}

    # --- Test 1: connectivity ---
    # A -> B -> Phenotype, plus isolated C -> D
    net = make_net(
        nodes=[
            {"id": "A", "type": "GENE"},
            {"id": "B", "type": "GENE"},
            {"id": "C", "type": "GENE"},
            {"id": "D", "type": "GENE"},
            {"id": "Phenotype", "type": "PHENOTYPE"},
        ],
        edges=[
            {"source": "A", "target": "B", "sign": 1,
             "evidence": [{"doi": "10.1234/x"}]},
            {"source": "B", "target": "Phenotype", "sign": 1,
             "evidence": [{"doi": "10.1234/y"}]},
            {"source": "C", "target": "D", "sign": 1,
             "evidence": [{"doi": "10.1234/z"}]},
        ],
    )
    r = run_audit(net)
    floating_ids = {n["id"] for n in r["check_1_connectivity"]["floating_nodes"]}
    assert floating_ids == {"C", "D"}, f"Expected {{C, D}} floating, got {floating_ids}"
    assert not r["check_1_connectivity"]["passed"]
    print("[1/6] connectivity: detected C, D floating  - OK")

    # --- Test 2: DOI ---
    net_no_doi = make_net(
        nodes=[
            {"id": "A", "type": "GENE"},
            {"id": "Phenotype", "type": "PHENOTYPE"},
        ],
        edges=[{"source": "A", "target": "Phenotype", "sign": 1,
                 "evidence": [{"title": "no doi"}]}],
    )
    r = run_audit(net_no_doi)
    assert not r["check_2_doi"]["passed"]
    assert r["check_2_doi"]["missing_count"] == 1
    print("[2/6] DOI presence: detected missing DOI  - OK")

    # --- Test 3: naming ---
    net_bad_name = make_net(
        nodes=[
            {"id": "1BRC", "type": "GENE"},  # wrong: a symbol must start with a letter
            {"id": "Phenotype", "type": "PHENOTYPE"},
        ],
        edges=[{"source": "1BRC", "target": "Phenotype", "sign": 1,
                 "evidence": [{"doi": "10.1234/x"}]}],
    )
    r = run_audit(net_bad_name)
    assert not r["check_3_naming"]["passed"]
    assert r["check_3_naming"]["violations"][0]["node_id"] == "1BRC"
    print("[3/7] naming: detected GENE id starting with a digit  - OK")

    net_casing = make_net(
        nodes=[{"id": "BRC1", "type": "GENE"}, {"id": "Brc1", "type": "GENE"},
               {"id": "SlGLK2", "type": "GENE"}, {"id": "Phenotype", "type": "PHENOTYPE"}],
        edges=[{"source": "BRC1", "target": "Phenotype", "sign": 1,
                "evidence": [{"doi": "10.1234/x"}]}],
    )
    r = run_audit(net_casing)
    assert r["check_3_naming"]["violations"] == []          # SlGLK2 is a legal symbol
    assert r["check_3_naming"]["casing_conflicts"] == [["BRC1", "Brc1"]]
    assert not r["check_3_naming"]["passed"]
    print("[3/7] naming: detected BRC1 / Brc1 casing conflict  - OK")

    # --- Test 4: is_source ---
    # Node A has no incoming; is_source=false -> mismatch
    net_bad_source = make_net(
        nodes=[
            {"id": "A", "type": "GENE", "is_source": False},  # should be true
            {"id": "B", "type": "GENE", "is_source": True},   # has incoming, wrong
            {"id": "Phenotype", "type": "PHENOTYPE"},
        ],
        edges=[
            {"source": "A", "target": "B", "sign": 1,
             "evidence": [{"doi": "10.1234/x"}]},
            {"source": "B", "target": "Phenotype", "sign": 1,
             "evidence": [{"doi": "10.1234/y"}]},
        ],
    )
    r = run_audit(net_bad_source)
    assert not r["check_4_is_source"]["passed"]
    mismatch_ids = {m["node_id"] for m in r["check_4_is_source"]["mismatches"]}
    assert mismatch_ids == {"A", "B"}
    print("[4/6] is_source: detected mismatches on A, B  - OK")

    # --- Test 5: phenotype ---
    net_two_phen = make_net(
        nodes=[
            {"id": "A", "type": "GENE"},
            {"id": "P1", "type": "PHENOTYPE"},
            {"id": "P2", "type": "PHENOTYPE"},
        ],
        edges=[{"source": "A", "target": "P1", "sign": 1,
                 "evidence": [{"doi": "10.1234/x"}]}],
    )
    r = run_audit(net_two_phen)
    assert not r["check_5_phenotype"]["passed"]
    assert "Multiple" in r["check_5_phenotype"]["issues"][0]
    print("[5/6] phenotype: detected two PHENOTYPE nodes  - OK")

    # --- Test 6: evidence grounding ---
    clean_edges = [
        {"source": "A", "target": "B", "sign": 1, "evidence": [{"doi": "10.1234/aaa"}]},
        {"source": "B", "target": "Phenotype", "sign": 1, "evidence": [{"doi": "10.1234/bbb"}]},
    ]
    clean_nodes = [
        {"id": "A", "type": "GENE", "is_source": True},
        {"id": "B", "type": "GENE", "is_source": False},
        {"id": "Phenotype", "type": "PHENOTYPE", "is_source": False},
    ]
    net_clean = make_net(nodes=clean_nodes, edges=clean_edges)

    r = run_audit(net_clean)                       # no evidence.json at all
    assert not r["check_6_evidence"]["passed"] and not r["check_6_evidence"]["present"]
    print("[6/6] evidence: unverified network reported as unchecked  - OK")

    r = run_audit(net_clean, evidence_for(clean_edges, "quarantine"))
    assert not r["check_6_evidence"]["passed"]
    assert len(r["check_6_evidence"]["ungrounded"]) == 2
    # Only A -> B (GENE -> GENE) blocks; B -> Phenotype touches a PHENOTYPE node.
    assert [(e["source"], e["target"]) for e in r["check_6_evidence"]["blocking"]] == [("A", "B")]
    print("[6/7] evidence: ungrounded edges surfaced, only the concrete one blocks  - OK")

    r = run_audit(net_clean, evidence_for(clean_edges, "repaired"))
    assert r["check_6_evidence"]["passed"], "substituted DOIs are reported, not blocking"
    assert r["check_6_evidence"]["counts"][SUBSTITUTED] == 2
    print("[6/7] evidence: substituted DOIs reported, not blocking  - OK")

    # An edge added after verification must not silently count as grounded.
    r = run_audit(make_net(nodes=clean_nodes + [{"id": "C", "type": "GENE"}],
                           edges=clean_edges + [{"source": "C", "target": "B", "sign": 1,
                                                 "evidence": [{"doi": "10.1234/ccc"}]}]),
                  evidence_for(clean_edges))
    assert len(r["check_6_evidence"]["unchecked"]) == 1
    print("[6/6] evidence: edge added after verification flagged  - OK")

    # Malformed DOI must fail check 2 (it passed the old truthiness test).
    r = run_audit(make_net(nodes=clean_nodes,
                           edges=[{"source": "A", "target": "Phenotype", "sign": 1,
                                   "evidence": [{"doi": "doi:10.1234/x"}]}]))
    assert r["check_2_doi"]["malformed_count"] == 1 and not r["check_2_doi"]["passed"]
    print("[2/6] doi: malformed 'doi:' prefix rejected  - OK")

    # --- Clean network: all pass ---
    r = run_audit(net_clean, evidence_for(clean_edges))
    for k in CHECK_KEYS:
        assert r[k]["passed"], f"{k} should pass on clean network: {r[k]}"
    assert not r["check_7_raw_checksum"]["checked"]      # no checksum recorded -> skipped
    print(f"[All {len(CHECK_KEYS)}] clean network: all checks pass  - OK")

    print("\nAll self-tests passed.")


if __name__ == "__main__":
    # If invoked as `python check_network_structure.py --self-test`
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        _self_test()
        sys.exit(0)
    import cli_exit
    cli_exit.run(main)
