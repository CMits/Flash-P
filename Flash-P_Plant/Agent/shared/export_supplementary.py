#!/usr/bin/env python3
"""
================================================================================
EXPORT SUPPLEMENTARY - Generate publication-ready CSV tables
================================================================================

Reads all JSON outputs from a network directory and produces CSV files
suitable for supplementary material in a publication.

The model reported is the best model (``best_model.best_model``): the best
refinement iteration if refinement ran, else network/, data/ and validation/.
Tables S3-S5 and S7-S9, the master CSV and Fig_Data come from it; Tables S1/S2
(curated edges, Step 1 tests) and evidence.json always come from data/.

USAGE:
    python export_supplementary.py <network_dir>
    python export_supplementary.py shoot_branching_network

OUTPUT:
    <network_dir>/supplementary/
        Table_S1_edges.csv
        Table_S2_perturbations.csv
        Table_S3_reconciled_perturbations.csv
        Table_S4_algebraic_equations.csv
        Table_S5_ode_equations.csv
        Table_S7a-c_*_results.csv
        Table_S8_method_comparison.csv
        master_test_level.csv          (comprehensive: values, complexity, paths)
        Fig_Data/
            accuracy_summary.csv
            complexity_accuracy.csv
            pathlength_accuracy.csv
            edge_list.csv
            evidence_per_edge.csv

================================================================================
"""

import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
import run_folder
import builder_tests
import evidence_join
import light_io
from flashp_version import get_version
from provenance.resolve import CO_MENTIONED, DATABASE, SUBSTITUTED, UNGROUNDED, normalise_status


# ---------------------------------------------------------------------------
# Evidence lookup for Tables S1-S3 (data/evidence.json, Step 1.6)
# ---------------------------------------------------------------------------

class _EvidenceLookup:
    """Per-claim status, flags, sentence and paper metadata from data/evidence.json.

    Light data files carry only a flat DOI, so everything a reader of Tables S1-S3
    wants to know about the citation comes from evidence.json. Without it the columns
    stay blank except ``verification``, which falls back to the file's own ``v`` flag
    ("q" = ungrounded).
    """

    def __init__(self, network_dir: Optional[Path], members: Optional[Dict[str, List[str]]] = None):
        ev = evidence_join.load_evidence(network_dir) if network_dir else None
        self.ev = ev or {}
        self.by_key = evidence_join.index_edges(ev)
        self.by_eid = {r.get("eid"): r for r in self.ev.get("edges", []) or [] if r.get("eid")}
        self.by_tid = {r.get("id"): r for r in self.ev.get("perturbations", []) or [] if r.get("id")}
        self.papers = self.ev.get("papers") or {}
        # A composite node (``mb``) has no evidence of its own; resolve its edges through
        # its members (and a node with aliases through them), as check 6 does
        # (evidence_join.grounding_sets / match_edge members=).
        # ``members`` is the caller's map (main() computes it once, from the reported
        # model's network, so S1-S3 agree with check 6 and every other table); a caller
        # that passes none (a direct/test call) gets it resolved here, from the SAME
        # best_model() result other tables use — never the hard-coded baseline.
        if members is not None:
            self.members = members
        else:
            self.members = {}
            if network_dir:
                net_file = best_model.best_model(network_dir).network
                if net_file.exists():
                    try:
                        self.members = evidence_join.grounding_sets(light_io.load(str(net_file)).get("nodes", []))
                    except (OSError, ValueError, KeyError) as e:
                        print(f"  WARNING: could not read {net_file} for composite members: {e}")

    def edge(self, edge: Dict) -> Optional[Dict]:
        """Curated edges share ids with evidence.json (Step 1.6 reads curated_edges.json);
        fall back to the (source, target, sign) join when the id is absent or re-used, and
        (for a composite endpoint) to the best record among its members."""
        rec = self.by_eid.get(edge.get("edge_id"))
        if rec is not None and str(rec.get("s")) == str(edge.get("source")) \
                and str(rec.get("t")) == str(edge.get("target")):
            return rec
        return evidence_join.match_edge(edge, self.by_key, members=self.members)

    def test(self, test_id: str) -> Optional[Dict]:
        return self.by_tid.get(test_id)

    def paper(self, doi: str, rec: Optional[Dict]) -> Dict:
        # The cited paper only: a substituted record's own DOI is a different paper.
        if doi:
            return self.papers.get(doi) or {}
        return self.papers.get((rec or {}).get("doi", "")) or {}

    @staticmethod
    def verification(rec: Optional[Dict], v_flag: Any = "") -> str:
        if rec is not None:
            return evidence_join.status_of(rec)
        return UNGROUNDED if v_flag == "q" else normalise_status(str(v_flag or ""))

    @staticmethod
    def sentence(rec: Optional[Dict], doi: str = "") -> str:
        return evidence_join.sentence_for(rec, doi)

    @staticmethod
    def flags(*sources: Any) -> str:
        out: List[str] = []
        for src in sources:
            for f in (src or []) if isinstance(src, list) else ([src] if src else []):
                if f not in out:
                    out.append(f)
        return ";".join(str(f) for f in out)


def _paper_cols(paper: Dict) -> Dict[str, Any]:
    return {'paper_title': paper.get('title', ''), 'authors': paper.get('authors', ''),
            'year': paper.get('year', ''), 'journal': paper.get('journal', '')}


def _quote_cols(rec: Optional[Dict], text: bool = True) -> Dict[str, Any]:
    """Step 1.6's check of the Step 1 quote against the cited paper — information only.

    ``quote_direction_ok`` is only set for a found quote: whether the direction words of
    the sentence found agree with the claim.
    """
    rec = rec or {}
    ok = rec.get("quote_direction_ok")
    cols = {'quote_check': rec.get('quote_check', '') or '',
            'quote_direction_ok': '' if ok is None else str(bool(ok))}
    return {'step1_quote': rec.get('quote', '') or '', **cols} if text else cols


def _judgement_cols(rec: Optional[Dict]) -> Dict[str, str]:
    """Step 1.6's judgement and its reason; blank for files from the old check."""
    rec = rec or {}
    return {'judgement': rec.get('judgement', '') or '',
            'judgement_reason': rec.get('judgement_reason', '') or ''}


# Per-network counts of the quote check, in network_summary.csv only (not Table S8, whose
# rows are per method): claims in the Step 1 files, like the evidence_* counts.
QUOTE_COLUMNS = ["quote_found", "quote_absent", "quote_unverifiable", "quote_none",
                 "quote_direction_mismatch"]


def quote_columns(ev: Optional[Dict]) -> Dict[str, int]:
    rows = [r for r in ((ev or {}).get("edges") or []) + ((ev or {}).get("perturbations") or [])
            if isinstance(r, dict)]
    outcome = [r.get("quote_check") or "" for r in rows]
    return {"quote_found": outcome.count("found"), "quote_absent": outcome.count("absent"),
            "quote_unverifiable": outcome.count("unverifiable"),
            "quote_none": sum(1 for o in outcome if o not in ("found", "absent", "unverifiable")),
            "quote_direction_mismatch": sum(1 for r in rows if r.get("quote_check") == "found"
                                            and r.get("quote_direction_ok") is False)}


def _kv(d: Any) -> str:
    return "; ".join(f"{k}={v}" for k, v in d.items()) if isinstance(d, dict) else str(d or "")


def export_edges(data: Dict, output_path: Path, network_dir: Optional[Path] = None,
                 members: Optional[Dict[str, List[str]]] = None):
    """Table S1: curated_edges.json (loaded through light_io) + evidence.json columns."""
    edges = data.get('edges', [])
    if not edges:
        return
    ev = _EvidenceLookup(network_dir, members)

    fieldnames = ['source', 'source_type', 'target', 'target_type',
                  'effect', 'edge_type', 'confidence', 'mechanism',
                  'doi', 'paper_title', 'authors', 'year', 'journal',
                  'evidence_sentence', 'verification', 'judgement', 'judgement_reason',
                  'substitute_doi', 'flags',
                  'step1_quote', 'quote_check', 'quote_direction_ok',
                  'species_validated']

    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for edge in edges:
            doi = light_io.get_doi(edge)
            rec = ev.edge(edge)
            sv = edge.get('species_validated', [])
            writer.writerow({
                'source': edge.get('source', ''),
                'source_type': light_io.normalise_node_type(edge.get('source_type', '')),
                'target': edge.get('target', ''),
                'target_type': light_io.normalise_node_type(edge.get('target_type', '')),
                'effect': edge.get('effect', ''),
                'edge_type': edge.get('edge_type', ''),
                'confidence': edge.get('confidence', '') or (rec or {}).get('confidence', ''),
                'mechanism': edge.get('mechanism', ''),
                'doi': doi,
                **_paper_cols(ev.paper(doi, rec)),
                'evidence_sentence': ev.sentence(rec, doi),
                'verification': ev.verification(rec, edge.get('verification', '')),
                **_judgement_cols(rec),
                'substitute_doi': evidence_join.substitute_doi(rec, doi),
                'flags': ev.flags((rec or {}).get('flags')),
                **_quote_cols(rec),
                'species_validated': sv if isinstance(sv, str) else ','.join(sv or []),
            })

    print(f"  Exported {len(edges)} edges to {output_path.name}")


def export_perturbations(data: Dict, output_path: Path, network_dir: Optional[Path] = None,
                         members: Optional[Dict[str, List[str]]] = None):
    """Table S2: perturbation_dataset.json (loaded through light_io) + evidence.json columns."""
    perts = data.get('perturbations', [])
    if not perts:
        return
    ev = _EvidenceLookup(network_dir, members)

    fieldnames = ['test_id', 'gene', 'perturbation_type', 'gene_modifier',
                  'exogenous_node', 'exogenous_value', 'comparison_baseline',
                  'phenotype_node', 'expected_direction', 'expected_magnitude',
                  'doi', 'paper_title', 'authors', 'year', 'journal',
                  'evidence_sentence', 'verification', 'judgement', 'judgement_reason',
                  'substitute_doi', 'flags',
                  'step1_quote', 'quote_check', 'quote_direction_ok',
                  'evidence_quality', 'species', 'notes']

    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for p in perts:
            exo = p.get('exogenous_supply', {}) or {}
            doi = light_io.get_doi(p)
            rec = ev.test(p.get('test_id', ''))
            writer.writerow({
                'test_id': p.get('test_id', ''),
                'gene': p.get('gene', ''),
                'perturbation_type': p.get('perturbation_type', ''),
                'gene_modifier': p.get('gene_modifier', ''),
                'exogenous_node': exo.get('node', '') if isinstance(exo, dict) else '',
                'exogenous_value': exo.get('value', '') if isinstance(exo, dict) else '',
                'comparison_baseline': p.get('comparison_baseline', ''),
                'phenotype_node': p.get('phenotype_node', ''),
                'expected_direction': light_io.normalise_direction(p.get('expected_direction', '')),
                'expected_magnitude': p.get('expected_magnitude', ''),
                'doi': doi,
                **_paper_cols(ev.paper(doi, rec)),
                'evidence_sentence': ev.sentence(rec, doi),
                'verification': ev.verification(rec, p.get('verification', '')),
                **_judgement_cols(rec),
                'substitute_doi': evidence_join.substitute_doi(rec, doi),
                'flags': ev.flags(p.get('flags'), (rec or {}).get('flags')),
                **_quote_cols(rec),
                'evidence_quality': p.get('evidence_quality', ''),
                'species': p.get('species', ''),
                'notes': p.get('notes', ''),
            })

    print(f"  Exported {len(perts)} perturbations to {output_path.name}")


def export_reconciled(data: Dict, output_path: Path, network_dir: Optional[Path] = None,
                      members: Optional[Dict[str, List[str]]] = None):
    """Table S3: reconciled_perturbation_dataset.json (loaded through light_io).

    Its own writer, because reconciled tests carry different fields from raw ones
    (network_gene, gene_modifiers, reconciliation_type) and, from trim3 on, the test's
    own species (``sp``), the original label before any refinement edit (``ed0``) and
    warning flags (``fl``).
    """
    perts = data.get('perturbations', [])
    if not perts:
        return
    ev = _EvidenceLookup(network_dir, members)

    fieldnames = ['test_id', 'gene', 'perturbation_type', 'network_gene', 'gene_modifiers',
                  'exogenous_supply', 'baseline_modifiers', 'comparison_baseline',
                  'reconciliation_type', 'phenotype_node', 'expected_direction',
                  'original_expected_direction', 'species', 'doi', 'verification', 'flags',
                  'quote_check', 'quote_direction_ok']

    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for p in perts:
            ng = p.get('network_gene') or []
            rec = ev.test(p.get('test_id', ''))
            writer.writerow({
                'test_id': p.get('test_id', ''),
                'gene': p.get('gene', ''),
                'perturbation_type': p.get('perturbation_type', ''),
                'network_gene': ng if isinstance(ng, str) else ';'.join(ng),
                'gene_modifiers': _kv(p.get('gene_modifiers')),
                'exogenous_supply': _kv(p.get('exogenous_supply')),
                'baseline_modifiers': _kv(p.get('baseline_modifiers')),
                'comparison_baseline': p.get('comparison_baseline', ''),
                'reconciliation_type': p.get('reconciliation_type', ''),
                'phenotype_node': p.get('phenotype_node', ''),
                'expected_direction': light_io.normalise_direction(p.get('expected_direction', '')),
                'original_expected_direction': light_io.normalise_direction(
                    p.get('original_expected_direction', '') or ''),
                'species': p.get('species', ''),
                'doi': light_io.get_doi(p),
                'verification': ev.verification(rec),
                'flags': ev.flags(p.get('flags'), (rec or {}).get('flags')),
                **_quote_cols(rec, text=False),
            })

    print(f"  Exported {len(perts)} reconciled perturbations to {output_path.name}")


def export_equations(data: Dict, output_path: Path, kind: str = "algebraic",
                     node_types: Optional[Dict[str, str]] = None):
    """Tables S4/S5: algebraic or ODE equations (loaded through light_io).

    Light equation files store the node type as ``ty`` (expanded to ``type``); ODE
    files omit it, so it is filled from network.json via ``node_types``.
    """
    equations = data.get('equations', [])
    if not equations:
        return
    node_types = node_types or {}

    fieldnames = ['node', 'node_type', 'activators', 'inhibitors', 'formula']

    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for eq in equations:
            node = eq.get('node', '')
            ntype = eq.get('type') or eq.get('node_type') or node_types.get(node, '')
            writer.writerow({
                'node': node,
                'node_type': light_io.normalise_node_type(ntype),
                'activators': ','.join(eq.get('activators', []) or []),
                'inhibitors': ','.join(eq.get('inhibitors', []) or []),
                'formula': eq.get('formula', ''),
            })

    print(f"  Exported {len(equations)} {kind} equations to {output_path.name}")


# ---------------------------------------------------------------------------
# Fit columns (network summary + Table S8) — spec §2.4 / §5.5
# ---------------------------------------------------------------------------

FIT_COLUMNS = [
    "fit_pre_refinement", "fit_post_refinement", "fit_algebraic_fixed",
    "fit_best_of_three", "fit_at_0_05", "direction_only_fit",
    "unchanged_fit", "unchanged_tests", "fit_all_tests",
    "tests_relabelled", "tests_removed", "tests_excluded", "fit_original_labels",
    "fit_excluding_flagged", "fit_in_scope", "tests_out_of_scope",
    "tests_held_out", "fit_seen_baseline", "fit_heldout_baseline", "heldout_leaked",
    "fit_mediated", "tests_on_direct_edge", "phenotype_direct_inputs",
    "duplicate_tests_skipped", "conflicting_tests_skipped", "self_baseline_tests_skipped", "replicated_tests",
    "target_species_test_share", "fit_target_species",
    "evidence_co_mentioned", "evidence_substituted", "evidence_database", "evidence_ungrounded",
    "evidence_supported", "evidence_partial", "evidence_contradicted", "evidence_unsupported",
    "evidence_script_settled",
]

# Result files, fits, the best method and the best iteration come from the shared
# resolver (best_model.py), so export and every other reader agree on the reported model.


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def run_mode_of(network_dir: Path) -> str:
    """The launcher mode recorded in pipeline_manifest.json ("max" / "trim" / "cheap"), or ""."""
    m = _read_json(Path(network_dir) / "pipeline_manifest.json")
    return str(m.get("run_mode", "") or "") if isinstance(m, dict) else ""


def _blank(v: Any) -> Any:
    return "" if v is None else v


def _changed(rows: List[Dict], label=None) -> List[Dict]:
    """The rows whose phenotype changed (expected increased or decreased): the reported fit
    is scored on these (``metrics.changed_fit``). ``label`` gives a row's expected direction."""
    label = label or (lambda r: r.get("expected_direction"))
    return [r for r in rows if light_io.normalise_direction(label(r)) != "unchanged"]


def _pct(rows: List[Dict]) -> Any:
    if not rows:
        return ""
    return round(100.0 * sum(1 for r in rows if r.get("correct")) / len(rows), 1)


def _metric(res: Optional[Dict], key: str) -> Any:
    v = ((res or {}).get("metrics") or {}).get(key)
    return v if v is not None else ""


def _tests_excluded(network_dir: Path, best_iteration: Optional[int],
                    removed: Iterable[str]) -> int:
    """Tests out of the reported model through a ``test_exclusion`` fix in an iteration up to
    the reported one (refinement_report.json, else the per-iteration fixes_applied.json
    files); 0 when the reported model is the baseline. A later iteration's exclusions are not
    in the reported model (structure check 8 audits the same range). Each test counts once,
    and only while it is missing from the reported model (``removed``): after a revert, the
    next iteration may repeat an exclusion, or restore the test. A fix without ``test_id``
    (legacy runs) counts once per fix."""
    if best_iteration is None:
        return 0
    ref = network_dir / "refinement"
    report = _read_json(ref / "refinement_report.json") if (ref / "refinement_report.json").exists() else None
    fixes = report.get("fixes_applied") if isinstance(report, dict) else None
    if not isinstance(fixes, list):
        fixes = []
        for n in best_model.iteration_numbers(network_dir):
            d = _read_json(best_model.iteration_dir(network_dir, n) / "fixes_applied.json")
            if isinstance(d, dict):
                fixes.extend({"iteration": n, **x} for x in d.get("fixes") or []
                             if isinstance(x, dict))

    def in_range(x: Dict) -> bool:
        try:
            return int(x.get("iteration")) <= best_iteration
        except (TypeError, ValueError):
            return False                   # FixApplied.iteration is required
    gone = {str(t) for t in removed}
    ids, no_id = set(), 0
    for x in fixes:
        if not (isinstance(x, dict) and x.get("action") == "test_exclusion" and in_range(x)):
            continue
        if x.get("test_id"):
            if str(x["test_id"]) in gone:
                ids.add(str(x["test_id"]))
        else:
            no_id += 1
    return len(ids) + no_id


# Step 1.6 judgements the reader makes; every other judgement is settled by the script
# before a reader sees the claim (quote not in the paper, no quote, paper not found, not read).
_READER_JUDGEMENTS = ("supported", "partial", "contradicted", "unsupported")


def _evidence_counts(network_dir: Path) -> Dict[str, int]:
    ev = evidence_join.load_evidence(network_dir) or {}
    counts = {CO_MENTIONED: 0, SUBSTITUTED: 0, DATABASE: 0, UNGROUNDED: 0,
              "script_settled": 0, "judged": 0,
              **{j: 0 for j in _READER_JUDGEMENTS}}
    for r in (ev.get("edges") or []) + (ev.get("perturbations") or []):
        if not isinstance(r, dict):
            continue
        st = normalise_status(r.get("verification", ""))
        if st in (CO_MENTIONED, SUBSTITUTED, DATABASE, UNGROUNDED):
            counts[st] += 1
        j = r.get("judgement")
        if j:                                   # absent on files from the old check
            counts[j if j in _READER_JUDGEMENTS else "script_settled"] += 1
            counts["judged"] += 1
    return counts


VALIDATION_CSVS = (
    (("validation_results.csv", "algebraic_validation_results.csv"), "Table_S7a_algebraic_results.csv"),
    (("ode_validation_results.csv",), "Table_S7b_ode_results.csv"),
    (("rwr_validation_results.csv",), "Table_S7c_rwr_results.csv"),
)


def validation_csv_sources(network_dir: Path, paths: best_model.ModelPaths
                           ) -> List[Tuple[Optional[Path], str]]:
    """(source CSV or None, Table S7 name) per method, from the reported model's results.
    refinement/iteration_0/ is the baseline's byte copy and holds its JSON results only, so
    when it is the reported model a missing CSV comes from validation/; a later iteration never
    borrows the baseline's CSVs."""
    folders = [paths.results_dir]
    if paths.iteration == 0:
        folders.append(Path(network_dir) / "validation")
    out = []
    for names, dst in VALIDATION_CSVS:
        src = next((f / n for f in folders for n in names if (f / n).exists()), None)
        out.append((src, dst))
    return out


def fit_columns(network_dir: Path, method: Optional[str] = None) -> Dict[str, Any]:
    """The FIT_COLUMNS values for one network.

    ``method=None`` uses the reported method (``best_model.reported_method``: the ODE) of the reported model — the
    best refinement iteration if refinement ran, else validation/ — whose tests also
    give ed0, fl and sp (R14: never data/ once refinement ran). Passing a method
    name ("Algebraic", "ODE", "RWR") gives that method's values instead (Table S8 rows).
    Network-level columns (relabelled/removed/excluded counts, species share, evidence
    counts) are the same either way. Relabels and removals are structure check 8's
    (``best_model.relabels_and_removals``): a relabel is a label that differs from ed0,
    from iteration_0 or from data/; a removal is a test of iteration_0 missing from the
    reported iteration, excluded or not. Percent values; "" when not computable.
    """
    paths = best_model.best_model(network_dir)
    validation = best_model.results_in(network_dir / "validation")
    it0_dir = best_model.iteration_dir(network_dir, 0)
    pre_results = best_model.results_in(it0_dir) or validation
    reported = best_model.results_in(paths.results_dir)

    m_rep = method or best_model.reported_method(reported)
    m_pre = method or best_model.reported_method(pre_results)
    res = reported.get(m_rep)

    tests = (light_io.load(str(paths.tests)).get("perturbations", [])
             if paths.tests.exists() else [])
    species = (light_io.load(str(paths.network)).get("metadata", {}).get("species", "")
               if paths.network.exists() else "")
    flags = {t.get("test_id"): _flag_list(t) for t in tests}
    # Only warning flags drop a test from fit_excluding_flagged (see WARNING_FLAG_PREFIXES).
    flagged = {tid for tid, fl in flags.items() if any(_is_warning_flag(f) for f in fl)}
    # Tests Step 3 judged outside what the equations can represent (PIPELINE_REFERENCE -> Encoding flags)
    out_of_scope = {tid for tid, fl in flags.items() if any(f.startswith(OUT_OF_SCOPE_FLAG) for f in fl)}
    target = {t.get("test_id") for t in tests
              if species and str(t.get("species", "")).strip().lower() == species.strip().lower()}
    changes = best_model.relabels_and_removals(network_dir, paths)
    detailed = (res or {}).get("detailed_results", []) or []

    # Fit scored against each test's ORIGINAL label where refinement changed it.
    original = {tid: light_io.normalise_direction(label)
                for tid, label in changes.relabels.items()}
    orig_label = lambda r: original.get(r.get("test_id"), r.get("expected_direction"))  # noqa: E731
    orig_hits = [r.get("predicted_direction") == orig_label(r) for r in _changed(detailed, orig_label)]
    fit_orig = round(100.0 * sum(orig_hits) / len(orig_hits), 1) if orig_hits else ""

    pre = best_model.fit_of(pre_results.get(m_pre))
    # The honest check: baseline fit on the tests the BUILDER never saw (builder_tests.py).
    held = builder_tests.held_out(str(network_dir))
    pre_rows = (pre_results.get(m_pre) or {}).get("detailed_results", []) or []
    # A held-back test whose gene has a direct phenotype edge citing the test's own paper was in
    # effect seen by the BUILDER: it counts in neither fit (heldout_leaked).
    leaked = builder_tests.leaked_held_out(str(network_dir), held)
    fit_seen, _ = builder_tests.split_fit([r for r in pre_rows if r.get("test_id") not in leaked], held) if held else (None, None)
    _, fit_held = builder_tests.split_fit(pre_rows, held - leaked) if held else (None, None)
    reported_net = light_io.load(str(paths.network)) if paths.network.exists() else {}
    post = best_model.fit_of(res)
    fits = [f for f in (best_model.fit_of(reported.get(m)) for m in best_model.METHODS)
            if f is not None]
    ev_counts = _evidence_counts(network_dir)
    return {
        "fit_pre_refinement": _blank(pre),
        "fit_post_refinement": _blank(post if post is not None else pre),
        "fit_algebraic_fixed": _blank(best_model.fit_of(reported.get("Algebraic"))),
        "fit_best_of_three": max(fits) if fits else "",
        "fit_at_0_05": _metric(res, "fit_at_reference_threshold"),
        "direction_only_fit": _metric(res, "direction_only_fit"),
        "unchanged_fit": _metric(res, "unchanged_fit"),
        "unchanged_tests": _metric(res, "unchanged_total"),
        "fit_all_tests": _metric(res, "overall_accuracy"),
        "tests_relabelled": len(changes.relabels),
        "tests_removed": len(changes.removed),
        "tests_excluded": _tests_excluded(network_dir, paths.iteration, changes.removed),
        "fit_original_labels": fit_orig,
        "fit_excluding_flagged": _pct(_changed([r for r in detailed if r.get("test_id") not in flagged])),
        "fit_in_scope": _pct(_changed([r for r in detailed if r.get("test_id") not in out_of_scope])),
        "tests_out_of_scope": len(out_of_scope),
        "tests_held_out": len(held) if held else "",
        "fit_seen_baseline": _blank(fit_seen),
        "fit_heldout_baseline": _blank(fit_held),
        "heldout_leaked": len(leaked) if held else "",
        # Fan-in: a gene wired straight to the phenotype predicts its own tests almost trivially.
        "fit_mediated": _pct(_changed([r for r in detailed if (r.get("path_length") or 0) >= 2])),
        "tests_on_direct_edge": sum(1 for r in _changed(detailed) if r.get("path_length") == 1),
        "phenotype_direct_inputs": len(builder_tests.phenotype_inputs(reported_net)) if reported_net else "",
        # What the validator skipped (a duplicate_of: flag it did not honour is scored).
        "duplicate_tests_skipped": len(_metric(res, "duplicate_tests") or []),
        # Tests sharing a simulation but not an observed direction (validation_common.split_conflicts)
        "conflicting_tests_skipped": sum(len(c.get("tests", [])) for c in (_metric(res, "conflicting_tests") or [])),
        # Tests compared with themselves (validation_common.split_self_baseline)
        "self_baseline_tests_skipped": len(_metric(res, "self_baseline_tests") or []),
        "replicated_tests": sum(1 for fl in flags.values() if any(f.startswith("n_papers:") for f in fl)),
        "target_species_test_share": round(100.0 * len(target) / len(tests), 1) if tests else "",
        "fit_target_species": _pct(_changed([r for r in detailed if r.get("test_id") in target])),
        "evidence_co_mentioned": ev_counts[CO_MENTIONED],
        "evidence_substituted": ev_counts[SUBSTITUTED],
        "evidence_database": ev_counts[DATABASE],
        "evidence_ungrounded": ev_counts[UNGROUNDED],
        # blank, not 0, when evidence.json comes from the old check (no judgements)
        **{f"evidence_{k}": ev_counts[k] if ev_counts["judged"] else ""
           for k in _READER_JUDGEMENTS + ("script_settled",)},
    }


# Encoding flags in a test's ``fl`` (PIPELINE_REFERENCE -> Encoding flags). Warning flags
# question the encoding and drop the test from fit_excluding_flagged; information flags
# never do (duplicates are not scored at all). A name ending in ":" matches as a prefix
# (twin:T003), any other name exactly. A flag in neither list - agent-written, or legacy
# such as opposite_class_cue - counts as a warning.
OUT_OF_SCOPE_FLAG = "out_of_scope:"
WARNING_FLAG_PREFIXES = ("opposite_class", "twin:", "baseline_suspect", "polarity_suspect",
                         "paralog_suspect", "condition_unencoded", "reference_line", "shape_wording",
                         OUT_OF_SCOPE_FLAG)
# environment_zero changes the sizes the model reports, never a predicted direction (log-linear: the
# level scales the condition's own term), so it is information.
INFO_FLAG_PREFIXES = ("inv", "n_papers:", "duplicate_of:", "reference_checked", "environment_zero")


def _flag_matches(flag: str, names) -> bool:
    return any(flag.startswith(n) if n.endswith(":") else flag == n for n in names)


def _is_warning_flag(flag: str) -> bool:
    return _flag_matches(flag, WARNING_FLAG_PREFIXES) or not _flag_matches(flag, INFO_FLAG_PREFIXES)


def _flag_list(test: Dict) -> List[str]:
    """A test's ``fl`` flags as a list of strings (TOON may give one string)."""
    fl = test.get("flags") or []
    return [fl] if isinstance(fl, str) else [str(f) for f in fl]


def _same_regulators(a_path: Path, b_path: Path) -> bool:
    """True when two algebraic-equation files give every node the same activators and
    inhibitors (formula text may differ)."""
    def regs(p: Path) -> Dict[str, Any]:
        if not p.exists():
            return {}
        return {q.get("node"): (sorted(q.get("activators") or []), sorted(q.get("inhibitors") or []))
                for q in light_io.load(str(p)).get("equations", [])}
    a = regs(a_path)
    return bool(a) and a == regs(b_path)


def _comparison_entries(mc_data: Any) -> List[Dict]:
    """method_comparison.json ``comparison`` as a list of dicts, whatever shape was written:
    a list of dicts (schema), a dict keyed by method name, or a single entry dict."""
    comp = mc_data.get("comparison", []) if isinstance(mc_data, dict) else mc_data
    if isinstance(comp, dict):
        if "method" in comp:
            return [comp]
        return [{"method": k, **v} for k, v in comp.items() if isinstance(v, dict)]
    return [e for e in comp if isinstance(e, dict)] if isinstance(comp, list) else []


def _ranking_score(row: Dict) -> float:
    """DARS, else FRS, for choosing the BEST row. A DARS of 0.0 is a real score (kappa 0),
    not a missing one, so it must not fall through to FRS as ``dars or frs`` did."""
    for key in ("dars", "rigor_score"):
        v = row.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return float("-inf")


# The algebraic engine has no tuned parameters; Table S8 says so rather than leaving a blank.
ALGEBRAIC_PARAMETERS = "fixed (no tuned parameters)"


def _parameters_of(method: str, res: Dict) -> str:
    """The tuned parameters of one result file, as method_comparison.json writes them
    (``K=0.5, n=2``, ``alpha=0.6``); ALGEBRAIC_PARAMETERS for the algebraic method."""
    params = res.get("parameters") if isinstance(res.get("parameters"), dict) else {}
    if method == "ODE" and params.get("K") is not None:
        return f"K={params['K']}, n={params.get('n')}"
    if method == "RWR":
        alpha = res.get("best_alpha")
        alpha = params.get("alpha") if alpha is None else alpha
        return f"alpha={alpha}" if alpha is not None else ""
    return ALGEBRAIC_PARAMETERS if method == "Algebraic" else ""


def export_method_comparison(network_dir: Path, output_path: Path,
                             paths: Optional[best_model.ModelPaths] = None):
    """
    Export per-method comparison CSV with fit, kappa+CI, MCC, and FRS.

    Reads the three validation results of the reported model (``paths``, default
    ``best_model.best_model(network_dir)``). Parameter strings describe that model: its
    folder's method_comparison.json when present (validation/ for the baseline), else,
    for a refinement iteration, its own result files (``_parameters_of``) — never
    validation/'s sweep, which describes the baseline.
    """
    paths = paths or best_model.best_model(network_dir)
    results = best_model.results_in(paths.results_dir)

    # Pull parameter strings from the reported model's method_comparison.json if present
    mc_path = paths.results_dir / "method_comparison.json"
    param_lookup: Dict[str, str] = {}
    if mc_path.exists():
        with open(mc_path, "r", encoding="utf-8") as f:
            mc_data = json.load(f)
        for entry in _comparison_entries(mc_data):
            name = str(entry.get("method", "")).lower()
            short = "ODE" if "ode" in name else ("RWR" if "rwr" in name else "Algebraic")
            param_lookup[short] = entry.get("best_params", "")
    elif paths.iteration is not None:
        param_lookup = {m: _parameters_of(m, r) for m, r in results.items()}

    if not str(param_lookup.get("Algebraic", "") or "").strip():
        param_lookup["Algebraic"] = ALGEBRAIC_PARAMETERS

    fieldnames = [
        "method", "fit", "kappa", "kappa_ci_lower", "kappa_ci_upper",
        "kappa_band", "mcc",
        "rigor_score", "rigor_band",
        "dars", "dars_band",
        "n_nodes", "n_edges", "n_tests", "t_effective", "mean_path_length",
        "easy_n", "easy_fit", "easy_kappa",
        "medium_n", "medium_fit", "medium_kappa",
        "hard_n", "hard_fit", "hard_kappa",
        "convergence_rate", "parameters",
    ] + FIT_COLUMNS

    rows = []
    for mname in best_model.METHODS:
        if mname not in results:
            continue
        m = results[mname].get("metrics", {})
        scope = m.get("tier2_scope", {}) or {}
        strat = m.get("stratified", {}) or {}
        easy = strat.get("easy", {}) or {}
        med = strat.get("medium", {}) or {}
        hard = strat.get("hard", {}) or {}
        rows.append({
            "method": mname,
            "fit": _blank(best_model.fit_of(results[mname])),
            "kappa": m.get("cohens_kappa", ""),
            "kappa_ci_lower": m.get("kappa_ci_lower", ""),
            "kappa_ci_upper": m.get("kappa_ci_upper", ""),
            "kappa_band": m.get("kappa_band", ""),
            "mcc": m.get("mcc", ""),
            "rigor_score": m.get("rigor_score", ""),
            "rigor_band": m.get("rigor_band", ""),
            "dars": m.get("dars", ""),
            "dars_band": m.get("dars_band", ""),
            "n_nodes": scope.get("n_nodes", ""),
            "n_edges": scope.get("n_edges", ""),
            "n_tests": scope.get("n_tests", ""),
            "t_effective": scope.get("t_effective", ""),
            "mean_path_length": scope.get("mean_path_length", ""),
            "easy_n": easy.get("n", ""),
            "easy_fit": easy.get("accuracy_pct", ""),
            "easy_kappa": easy.get("cohens_kappa", ""),
            "medium_n": med.get("n", ""),
            "medium_fit": med.get("accuracy_pct", ""),
            "medium_kappa": med.get("cohens_kappa", ""),
            "hard_n": hard.get("n", ""),
            "hard_fit": hard.get("accuracy_pct", ""),
            "hard_kappa": hard.get("cohens_kappa", ""),
            "convergence_rate": m.get("convergence_rate", ""),
            "parameters": param_lookup.get(mname, ""),
            **fit_columns(network_dir, method=mname),
        })

    if not rows:
        return

    # Append the REPORTED row: a copy of the reported method's row (best_model.reported_method)
    reported_name = best_model.reported_method(results)
    rep_row = next((r for r in rows if r["method"] == reported_name), None)
    if rep_row:
        rep_copy = dict(rep_row)
        rep_copy["method"] = "REPORTED"
        rep_copy["convergence_rate"] = ""
        rep_copy["parameters"] = f"reported method: {reported_name}"
        rows.append(rep_copy)

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"  Exported {len(rows)} rows to {output_path.name}")


def export_stratified_results(network_dir: Path, output_path: Path,
                              paths: Optional[best_model.ModelPaths] = None):
    """
    Export Table_S9 — per-method stratified results by difficulty.

    One row per (method × stratum): fit, kappa, n, correct, from the reported
    model's validation results (``paths``, default ``best_model.best_model(network_dir)``).
    """
    results = best_model.results_in((paths or best_model.best_model(network_dir)).results_dir)

    fieldnames = [
        "method", "stratum", "n", "correct", "fit_pct",
        "cohens_kappa", "kappa_note",
    ]

    rows = []
    for mname in best_model.METHODS:
        if mname not in results:
            continue
        strat = results[mname].get("metrics", {}).get("stratified", {}) or {}
        for stratum in ["easy", "medium", "hard"]:
            data = strat.get(stratum, {}) or {}
            rows.append({
                "method": mname,
                "stratum": stratum,
                "n": data.get("n", ""),
                "correct": data.get("correct", ""),
                "fit_pct": data.get("accuracy_pct", ""),
                "cohens_kappa": data.get("cohens_kappa", ""),
                "kappa_note": data.get("kappa_note", "") or "",
            })

    if not rows:
        return

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"  Exported {len(rows)} rows to {output_path.name}")


# ---------------------------------------------------------------------------
# Master test-level CSV (per-network, comprehensive)
# ---------------------------------------------------------------------------

MASTER_FIELDNAMES = [
    # Identity
    "network", "species", "method",
    "test_id", "gene", "perturbation_type",
    # Reconciliation
    "in_network", "network_gene", "reconciliation_type",
    "gene_modifiers", "n_gene_mods",
    "exogenous_supply", "n_exogenous",
    "comparison_baseline",
    "expected_magnitude", "notes",
    # Classification
    "modelled_as", "complexity_score", "complexity_label",
    # Biological expectation
    "expected_direction",
    # Simulation results (numerical)
    "wt_value", "perturbed_value", "comparison_baseline_value",
    "ratio", "log2_fold_change",
    "direction_threshold",
    # Simulation prediction
    "predicted_direction", "correct",
    # Convergence
    "converged", "iterations",
    # Graph topology
    "path_length", "path",
    "phenotype_node",
    # Evidence
    "evidence_doi",
]


def _load_reconciled(recon_path: Path) -> Dict:
    """Load a reconciled tests file into a dict keyed by test_id."""
    if not recon_path.exists():
        return {}
    d = light_io.load(str(recon_path))
    mapping: Dict[str, Dict] = {}
    for p in d.get("perturbations", []):
        tid = p.get("test_id", "")
        net_gene = p.get("network_gene") or []
        if isinstance(net_gene, str):
            net_gene = [net_gene]
        gm = p.get("gene_modifiers") or {}
        if not isinstance(gm, dict):
            gm = {}
        exo = p.get("exogenous_supply") or {}
        if isinstance(exo, dict) and "node" in exo:
            exo = {exo["node"]: exo.get("value", exo.get("amount", 1.0))}
        mod_nodes = [n for n, m in gm.items() if m != 1.0]
        n_exo = len(exo) if isinstance(exo, dict) and "node" not in exo else (1 if exo else 0)
        mapping[tid] = {
            "in_network": p.get("in_network", True),
            "network_gene": net_gene,
            "gene_modifiers": gm,
            "mod_nodes": mod_nodes,
            "n_gene_mods": len(mod_nodes),
            "exogenous_supply": exo,
            "n_exo": n_exo,
            "reconciliation_type": p.get("reconciliation_type", ""),
            "expected_magnitude": p.get("expected_magnitude", ""),
            "notes": p.get("notes", ""),
        }
    return mapping


def _classify_perturbation(n_gm: int, n_exo: int) -> str:
    if n_gm == 0 and n_exo == 0:
        return "control"
    elif n_gm == 0:
        return "treatment_only"
    elif n_gm == 1 and n_exo == 0:
        return "single_mutation"
    elif n_gm == 1:
        return "mutation_plus_treatment"
    elif n_gm == 2 and n_exo == 0:
        return "double_mutation"
    elif n_gm == 2:
        return "double_mutation_plus_treatment"
    elif n_exo == 0:
        return f"multi_mutation_{n_gm}"
    else:
        return f"multi_mutation_{n_gm}_plus_treatment"


def export_master_test_level(network_dir: Path, output_path: Path,
                             paths: Optional[best_model.ModelPaths] = None):
    """Export comprehensive per-test CSV with simulation values, complexity, paths,
    for the reported model (``paths``, default ``best_model.best_model(network_dir)``)."""
    paths = paths or best_model.best_model(network_dir)
    # Determine network label and species from network.json metadata
    net_json_path = paths.network
    net_label = run_folder.parse(network_dir.name.replace("_network", "")).trait.replace("_", " ").title()
    species = ""
    if net_json_path.exists():
        nd = light_io.load(str(net_json_path))
        meta = nd.get("metadata", {})
        species = meta.get("species", "")
        if meta.get("phenotype"):
            net_label = meta["phenotype"].replace("_", " ").title()

    recon = _load_reconciled(paths.tests)
    results = best_model.results_in(paths.results_dir)
    rows: List[Dict] = []

    for mname in best_model.METHODS:
        if mname not in results:
            continue
        for r in results[mname].get("detailed_results", []):
            tid = r.get("test_id", "")
            m = recon.get(tid, {})

            net_genes = m.get("network_gene", [])
            gm = m.get("gene_modifiers", {})
            mod_nodes = m.get("mod_nodes", [])
            exo = m.get("exogenous_supply", {})
            n_gm = m.get("n_gene_mods", 0)
            n_exo = m.get("n_exo", 0)

            # Fallback: infer from detailed_results when reconciled data is missing
            if not m:
                gene = r.get("gene", "")
                gm_val = r.get("gene_modifier")
                exo_node = r.get("exogenous_node")
                exo_val = r.get("exogenous_value")
                if gene and gm_val is not None and gm_val != 1.0:
                    gm = {gene: gm_val}
                    mod_nodes = [gene]
                    n_gm = 1
                if exo_node:
                    exo = {exo_node: exo_val or 1.0}
                    n_exo = 1

            modelled_as = _classify_perturbation(n_gm, n_exo)
            complexity_score = r.get("complexity_score", max(n_gm + n_exo, 1))
            complexity_label = r.get("complexity_label", "")
            if not complexity_label:
                total = max(n_gm + n_exo, 1)
                complexity_label = "easy" if total == 1 else ("medium" if total == 2 else "hard")

            gm_str = "; ".join(f"{k}={v}" for k, v in gm.items()) if gm else ""
            exo_str = "; ".join(f"{k}={v}" for k, v in exo.items()) if exo else ""
            path_list = r.get("path") or []
            path_str = " > ".join(path_list) if path_list else ""

            rows.append({
                "network": net_label,
                "species": species,
                "method": mname,
                "test_id": tid,
                "gene": r.get("gene", ""),
                "perturbation_type": r.get("perturbation_type", ""),
                "in_network": m.get("in_network", True),
                "network_gene": ",".join(net_genes) if net_genes else r.get("gene", ""),
                "reconciliation_type": m.get("reconciliation_type", ""),
                "gene_modifiers": gm_str,
                "n_gene_mods": n_gm,
                "exogenous_supply": exo_str,
                "n_exogenous": n_exo,
                "comparison_baseline": r.get("comparison_baseline", "WT"),
                "expected_magnitude": m.get("expected_magnitude", ""),
                "notes": m.get("notes", ""),
                "modelled_as": modelled_as,
                "complexity_score": complexity_score,
                "complexity_label": complexity_label,
                "expected_direction": r.get("expected_direction", ""),
                "wt_value": r.get("wt_value", ""),
                "perturbed_value": r.get("perturbed_value", ""),
                "comparison_baseline_value": r.get("comparison_baseline_value", ""),
                "ratio": r.get("ratio", ""),
                "log2_fold_change": r.get("log2_fold_change", ""),
                "direction_threshold": r.get("direction_threshold", ""),
                "predicted_direction": r.get("predicted_direction", ""),
                "correct": 1 if r.get("correct") else 0,
                "converged": 1 if r.get("converged") else 0,
                "iterations": r.get("iterations", ""),
                "path_length": r.get("path_length", ""),
                "path": path_str,
                "phenotype_node": r.get("phenotype_node", ""),
                "evidence_doi": r.get("evidence_doi", ""),
            })

    if not rows:
        print("  WARNING: No validation results found for master CSV")
        return

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=MASTER_FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    n_methods = len(set(r["method"] for r in rows))
    correct = sum(r["correct"] for r in rows)
    total = len(rows)
    print(f"  Exported {total} rows ({total // n_methods} tests x {n_methods} methods) "
          f"to {output_path.name}  [{correct}/{total} correct = "
          f"{round(correct / total * 100, 1)}%]")
    return rows


# ---------------------------------------------------------------------------
# Fig_Data CSVs (per-network analysis summaries)
# ---------------------------------------------------------------------------

def export_fig_data(network_dir: Path, master_rows: List[Dict], output_dir: Path,
                    paths: Optional[best_model.ModelPaths] = None):
    """Generate Fig_Data analysis CSVs from master_test_level rows (reported model)."""
    from collections import defaultdict

    paths = paths or best_model.best_model(network_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not master_rows:
        return

    net_label = master_rows[0]["network"]

    # --- accuracy_summary.csv ---
    acc = defaultdict(lambda: {"c": 0, "t": 0})
    for r in master_rows:
        acc[r["method"]]["t"] += 1
        acc[r["method"]]["c"] += r["correct"]

    p = output_dir / "accuracy_summary.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["network", "method", "n_correct", "n_total", "fit_pct"])
        for meth in sorted(acc):
            g = acc[meth]
            a = round(g["c"] / g["t"] * 100, 1) if g["t"] else 0
            w.writerow([net_label, meth, g["c"], g["t"], a])
    print(f"  Fig_Data: accuracy_summary.csv ({len(acc)} methods)")

    # --- complexity_accuracy.csv ---
    groups = defaultdict(lambda: {"c": 0, "t": 0})
    for r in master_rows:
        k = (r["method"], r["complexity_label"], r["complexity_score"])
        groups[k]["t"] += 1
        groups[k]["c"] += r["correct"]

    p = output_dir / "complexity_accuracy.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["network", "method", "complexity_label", "complexity_score",
                     "n_correct", "n_total", "fit_pct"])
        for (meth, label, score), g in sorted(groups.items()):
            a = round(g["c"] / g["t"] * 100, 2) if g["t"] else 0
            w.writerow([net_label, meth, label, score, g["c"], g["t"], a])
    print(f"  Fig_Data: complexity_accuracy.csv ({len(groups)} groups)")

    # --- pathlength_accuracy.csv ---
    pl_groups = defaultdict(lambda: {"c": 0, "t": 0})
    for r in master_rows:
        sp = r.get("path_length")
        if not isinstance(sp, int) or sp < 0:
            continue
        pl = min(sp, 7)
        k = (r["method"], pl)
        pl_groups[k]["t"] += 1
        pl_groups[k]["c"] += r["correct"]

    p = output_dir / "pathlength_accuracy.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["network", "method", "path_length", "n_correct", "n_total", "fit_pct"])
        for (meth, pl), g in sorted(pl_groups.items()):
            a = round(g["c"] / g["t"] * 100, 2) if g["t"] else 0
            w.writerow([net_label, meth, pl, g["c"], g["t"], a])
    print(f"  Fig_Data: pathlength_accuracy.csv ({len(pl_groups)} groups)")

    # --- edge_list.csv ---
    net_json = paths.network
    if net_json.exists():
        nd = light_io.load(str(net_json))
        node_types = {n["id"]: n.get("type", "") for n in nd.get("nodes", [])}
        edge_rows = []
        for e in nd.get("edges", []):
            ev = e.get("evidence") or []
            doi = light_io.get_doi(e)
            edge_rows.append({
                "network": net_label,
                "edge_id": e.get("edge_id", ""),
                "source": e["source"],
                "source_type": node_types.get(e["source"], ""),
                "target": e["target"],
                "target_type": node_types.get(e["target"], ""),
                "sign": e.get("sign", ""),
                "effect": e.get("effect", ""),
                "mechanism": e.get("mechanism", ""),
                "n_evidence": len(ev),
                "doi_list": doi,
            })

        p = output_dir / "edge_list.csv"
        if edge_rows:
            fields = list(edge_rows[0].keys())
            with open(p, "w", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=fields).writeheader()
                csv.DictWriter(f, fieldnames=fields).writerows(edge_rows)
            print(f"  Fig_Data: edge_list.csv ({len(edge_rows)} edges)")

    # --- evidence_per_edge.csv ---
    curated_path = network_dir / "data" / "curated_edges.json"
    if curated_path.exists():
        cd = light_io.load(str(curated_path))
        # in_model: is this curated claim an edge of the built network? Light curated
        # files carry no in_model field, so the old column was always blank.
        net_pairs = set()
        if net_json.exists():
            net_pairs = {(x.get("source"), x.get("target"))
                         for x in light_io.load(str(net_json)).get("edges", [])}
        ev_rows = []
        for e in cd.get("edges", []):
            doi = light_io.get_doi(e)
            ev_rows.append({
                "network": net_label,
                "edge_id": e.get("edge_id", ""),
                "source": e.get("source", ""),
                "target": e.get("target", ""),
                "sign": e.get("sign", ""),
                "confidence": e.get("confidence", ""),
                "in_model": ((e.get("source"), e.get("target")) in net_pairs
                             if net_json.exists() else e.get("in_model", "")),
                "n_papers": 1 if doi else 0,
                "dois": doi,
            })

        p = output_dir / "evidence_per_edge.csv"
        if ev_rows:
            fields = list(ev_rows[0].keys())
            with open(p, "w", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=fields).writeheader()
                csv.DictWriter(f, fieldnames=fields).writerows(ev_rows)
            print(f"  Fig_Data: evidence_per_edge.csv ({len(ev_rows)} edges)")

    # --- master_test_level.csv (copy into Fig_Data) ---
    p = output_dir / "master_test_level.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=MASTER_FIELDNAMES)
        writer.writeheader()
        writer.writerows(master_rows)
    print(f"  Fig_Data: master_test_level.csv ({len(master_rows)} rows)")

    # --- all_networks_test_level.csv (simpler version matching export_all_csvs.py format) ---
    simple_fields = [
        "network", "method", "test_id", "gene", "mapped_node",
        "perturbation_type", "modelled_as", "treatment",
        "predicted_direction", "expected_direction", "correct",
        "phenotype_node", "shortest_path_length",
        "complexity_score", "complexity_label",
    ]
    simple_rows = []
    for r in master_rows:
        simple_rows.append({
            "network": r["network"],
            "method": r["method"],
            "test_id": r["test_id"],
            "gene": r["gene"],
            "mapped_node": r["network_gene"],
            "perturbation_type": r["perturbation_type"],
            "modelled_as": r["modelled_as"],
            "treatment": r["exogenous_supply"],
            "predicted_direction": r["predicted_direction"],
            "expected_direction": r["expected_direction"],
            "correct": r["correct"],
            "phenotype_node": r["phenotype_node"],
            "shortest_path_length": r["path_length"],
            "complexity_score": r["complexity_score"],
            "complexity_label": r["complexity_label"],
        })

    p = output_dir / "all_networks_test_level.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=simple_fields)
        writer.writeheader()
        writer.writerows(simple_rows)
    print(f"  Fig_Data: all_networks_test_level.csv ({len(simple_rows)} rows)")

    # --- network_summary.csv (one-row summary with accuracy + FRS per method) ---
    acc_by_method = defaultdict(lambda: {"c": 0, "t": 0})
    for r in master_rows:
        acc_by_method[r["method"]]["t"] += 1
        acc_by_method[r["method"]]["c"] += r["correct"]

    species = master_rows[0].get("species", "") if master_rows else ""
    n_nodes = 0
    n_edges = 0
    if net_json.exists():
        nd = light_io.load(str(net_json))
        # Count the actual lists, never metadata.total_nodes/total_edges: a refinement
        # iteration's snapshot can leave those stale after a fix adds or removes edges
        # (KNOWN_ISSUES.md).
        n_nodes = len(nd.get("nodes", []))
        n_edges = len(nd.get("edges", []))

    alg = acc_by_method.get("Algebraic", {"c": 0, "t": 0})
    ode = acc_by_method.get("ODE", {"c": 0, "t": 0})
    rwr = acc_by_method.get("RWR", {"c": 0, "t": 0})

    # Pull per-method kappa, FRS, DARS, t_effective from the reported model's results
    results = best_model.results_in(paths.results_dir)
    method_stats: Dict[str, Dict] = {}
    t_effective = ""
    for mname, key in (("Algebraic", "alg"), ("ODE", "ode"), ("RWR", "rwr")):
        if mname in results:
            m = results[mname].get("metrics", {})
            scope = m.get("tier2_scope", {}) or {}
            if t_effective == "" and scope.get("t_effective") is not None:
                t_effective = scope.get("t_effective", "")
            method_stats[key] = {
                "kappa": m.get("cohens_kappa", ""),
                "mcc": m.get("mcc", ""),
                "frs": m.get("rigor_score", ""),
                "frs_band": m.get("rigor_band", ""),
                "dars": m.get("dars", ""),
                "dars_band": m.get("dars_band", ""),
            }
        else:
            method_stats[key] = {
                "kappa": "", "mcc": "", "frs": "", "frs_band": "",
                "dars": "", "dars_band": "",
            }

    # FRS_best and DARS_best = max across methods
    numeric_frs = [s["frs"] for s in method_stats.values() if isinstance(s["frs"], (int, float))]
    frs_best = max(numeric_frs) if numeric_frs else ""
    numeric_dars = [s["dars"] for s in method_stats.values() if isinstance(s["dars"], (int, float))]
    dars_best = max(numeric_dars) if numeric_dars else ""

    frs_best_band = ""
    dars_best_band = ""
    try:
        from rigor_score import band_label
        if numeric_frs:
            frs_best_band = band_label(frs_best)
        if numeric_dars:
            dars_best_band = band_label(dars_best)
    except Exception:
        pass

    fit = fit_columns(network_dir)
    quotes = quote_columns(evidence_join.load_evidence(network_dir))

    p = output_dir / "network_summary.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "network", "species", "n_nodes", "n_edges", "n_tests", "t_effective",
            "algebraic_fit", "ode_fit", "rwr_fit",
            "algebraic_kappa", "ode_kappa", "rwr_kappa",
            "algebraic_frs", "ode_frs", "rwr_frs",
            "algebraic_dars", "ode_dars", "rwr_dars",
            "frs_best", "frs_best_band",
            "dars_best", "dars_best_band",
        ] + FIT_COLUMNS + QUOTE_COLUMNS + ["run_mode"])
        w.writerow([
            net_label, species, n_nodes, n_edges, alg["t"], t_effective,
            round(alg["c"] / alg["t"] * 100, 1) if alg["t"] else 0,
            round(ode["c"] / ode["t"] * 100, 1) if ode["t"] else 0,
            round(rwr["c"] / rwr["t"] * 100, 1) if rwr["t"] else 0,
            method_stats["alg"]["kappa"],
            method_stats["ode"]["kappa"],
            method_stats["rwr"]["kappa"],
            method_stats["alg"]["frs"],
            method_stats["ode"]["frs"],
            method_stats["rwr"]["frs"],
            method_stats["alg"]["dars"],
            method_stats["ode"]["dars"],
            method_stats["rwr"]["dars"],
            frs_best, frs_best_band,
            dars_best, dars_best_band,
        ] + [fit[c] for c in FIT_COLUMNS] + [quotes[c] for c in QUOTE_COLUMNS] + [run_mode_of(network_dir)])
    print(f"  Fig_Data: network_summary.csv (1 row, FRS_best={frs_best} {frs_best_band}, "
          f"DARS_best={dars_best} {dars_best_band}, fit pre/post refinement="
          f"{fit['fit_pre_refinement']}/{fit['fit_post_refinement']})")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    network_dir = Path(sys.argv[1])
    if not network_dir.is_absolute():
        network_dir = Path.cwd() / network_dir

    if not network_dir.exists():
        print(f"Error: Directory not found: {network_dir}")
        sys.exit(1)

    output_dir = network_dir / 'supplementary'
    output_dir.mkdir(parents=True, exist_ok=True)

    paths = best_model.best_model(network_dir)
    if not paths.network.exists():
        print(f"Error: no network file ({paths.network}) — build the network first", file=sys.stderr)
        sys.exit(1)
    print(f"\nExporting supplementary tables from: {network_dir.name}")
    print(f"Flash-P version: {get_version()}")
    print(f"Model: {paths.label}")
    print(f"Output directory: {output_dir}")

    # Tables S1-S5 are read through light_io (short keys, TOON-safe) and joined to
    # data/evidence.json; plain json.load of the Light files gave blank S3/S4 rows.
    net_json = paths.network
    net_nodes = light_io.load(str(net_json)).get('nodes', [])
    node_types = {n['id']: n.get('type', '') for n in net_nodes}
    # Composite (``mb``) membership, from the SAME best_model() result as every other
    # table (and as structure check 6) — never the hard-coded baseline network.
    members = evidence_join.grounding_sets(net_nodes)

    # Table S1: Curated edges
    edges_path = network_dir / 'data' / 'curated_edges.json'
    if edges_path.exists():
        export_edges(light_io.load(str(edges_path)), output_dir / 'Table_S1_edges.csv',
                    network_dir, members)

    # Table S2: Perturbation dataset
    pert_path = network_dir / 'data' / 'perturbation_dataset.json'
    if pert_path.exists():
        export_perturbations(light_io.load(str(pert_path)),
                             output_dir / 'Table_S2_perturbations.csv', network_dir, members)

    # Table S3: Reconciled perturbations (the reported model's tests)
    if paths.tests.exists():
        export_reconciled(light_io.load(str(paths.tests)),
                          output_dir / 'Table_S3_reconciled_perturbations.csv', network_dir, members)

    # Table S4: Algebraic equations (the reported model's)
    if paths.equations.exists():
        export_equations(light_io.load(str(paths.equations)),
                         output_dir / 'Table_S4_algebraic_equations.csv', 'algebraic', node_types)

    # Table S5: ODE equations. Task 3's ode_validator --iteration N writes ode_equations.json
    # into the iteration's OWN results folder (the Hill formulas actually simulated there),
    # so that file wins when present (controller ruling, supersedes the "no ODE snapshot"
    # premise). Otherwise: refinement snapshots carry no ODE file, and the ODE form is derived
    # node by node from the algebraic regulators, so network/ode_equations.json describes the
    # reported model only while refinement left those regulators unchanged.
    iter_ode_path = paths.results_dir / 'ode_equations.json'
    ode_path = network_dir / 'validation' / 'ode_equations.json'
    if not ode_path.exists():
        ode_path = network_dir / 'network' / 'ode_equations.json'
    base_alg = network_dir / 'network' / 'algebraic_equations.json'
    if iter_ode_path.exists():
        export_equations(light_io.load(str(iter_ode_path)),
                         output_dir / 'Table_S5_ode_equations.csv', 'ODE', node_types)
    elif ode_path.exists():
        if paths.iteration is None or _same_regulators(base_alg, paths.equations):
            export_equations(light_io.load(str(ode_path)),
                             output_dir / 'Table_S5_ode_equations.csv', 'ODE', node_types)
        else:
            print(f"  Table S5 skipped: {paths.label} changed the equations' regulators, "
                  f"and network/ode_equations.json describes the baseline")

    # Table S7: Validation results for ALL THREE methods (the validators' --csv output)
    import shutil
    for src_path, dst_name in validation_csv_sources(network_dir, paths):
        if src_path is not None:
            shutil.copy2(src_path, output_dir / dst_name)
            print(f"  Copied {src_path.parent.name}/{src_path.name} to {dst_name}")
        else:
            print(f"  WARNING: no CSV for {dst_name} in {paths.results_dir.name}/")

    # Table S8: Method comparison (reads directly from validation_results.json files)
    export_method_comparison(network_dir, output_dir / 'Table_S8_method_comparison.csv', paths)

    # Table S9: Stratified results (fit + kappa per difficulty stratum)
    export_stratified_results(network_dir, output_dir / 'Table_S9_stratified_results.csv', paths)

    # Master test-level CSV (comprehensive: values, complexity, paths, evidence)
    master_rows = export_master_test_level(network_dir, output_dir / 'master_test_level.csv', paths)

    # Fig_Data analysis CSVs (per-network)
    fig_dir = output_dir / 'Fig_Data'
    if master_rows:
        export_fig_data(network_dir, master_rows, fig_dir, paths)

    print(f"\nDone. All supplementary tables saved to: {output_dir}")


if __name__ == '__main__':
    main()
