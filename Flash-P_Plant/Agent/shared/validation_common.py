#!/usr/bin/env python3
"""
================================================================================
VALIDATION COMMON - Shared utilities for all Flash-P validators
================================================================================

Extracts shared code from flashp_validator.py, ode_validator.py, and
rwr_validator.py into a single module for consistency and deduplication.

Provides:
- Data classes (Equation, Perturbation, ValidationResult)
- Network/perturbation loaders
- Metrics calculation (accuracy, kappa, MCC, F1, bootstrap CIs)
- Direction classification
- CSV export for supplementary tables
- Perturbation complexity & path length scoring

All three validators import from this module and only implement their
specific simulation logic.

================================================================================
"""

import csv
import json
import math
import random
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

from flashp_version import get_version


# ============================================================================
# DIRECTION THRESHOLDS (spec Decision D8)
# ============================================================================
# One shared value for the algebraic and ODE engines and for the Studio
# (visual/flashp-prop-core.js TOL, visual/flashp-sim.js classifyDirection).
# A ratio within +-1% of the baseline counts as "unchanged". 0.05 was the
# historical value; fit re-scored at 0.05 is still written to
# metrics['fit_at_reference_threshold'] so older numbers stay comparable.
# The random-walk validator keeps its own signal threshold.
DIRECTION_THRESHOLD = 0.01
REFERENCE_THRESHOLD = 0.05


# ============================================================================
# DATA STRUCTURES
# ============================================================================

@dataclass
class Equation:
    """Represents a single node's algebraic equation."""
    node: str
    node_type: str
    activators: List[str] = field(default_factory=list)
    inhibitors: List[str] = field(default_factory=list)
    exogenous_positive: List[str] = field(default_factory=list)
    exogenous_negative: List[str] = field(default_factory=list)


@dataclass
class AlgebraicNetwork:
    """Network loaded from algebraic_equations.json (for flashp/ode validators)."""
    metadata: Dict[str, Any]
    equations: Dict[str, Equation]
    phenotype_node: str


@dataclass
class Perturbation:
    """A single perturbation test case."""
    test_id: str
    gene: str
    network_gene: Optional[str]
    perturbation_type: str
    gene_modifiers: Dict[str, float]
    exogenous_supply: Dict[str, float]
    expected_direction: str
    phenotype_node: str
    comparison_baseline: str
    in_network: bool
    additional_genes: List[str] = field(default_factory=list)
    baseline_modifiers: Dict[str, float] = field(default_factory=dict)
    baseline_exogenous: Dict[str, float] = field(default_factory=dict)
    # Evidence fields (populated from perturbation dataset if available)
    evidence_sentence: str = ""
    evidence_doi: str = ""
    # Warning flags (``fl``) from encoding_checklist.py and the agents
    flags: List[str] = field(default_factory=list)
    # encoding_key() of the test as written in the tests file (load_perturbations sets it);
    # split_duplicates honours a duplicate_of: flag only between equal keys.
    encoding_key: str = ""


@dataclass
class TestResult:
    """Enhanced result of a single perturbation test with full transparency."""
    test_id: str
    gene: str
    perturbation_type: str
    gene_modifier: float
    # Computed values
    wt_value: float
    perturbed_value: float
    comparison_baseline: str
    comparison_baseline_value: float
    ratio: float
    log2_fold_change: float
    # Direction classification
    direction_threshold: float
    predicted_direction: str
    expected_direction: str
    correct: bool
    # Simulation metadata
    phenotype_node: str
    converged: bool
    iterations: int
    # Complexity & path metrics
    complexity_score: int = 1
    complexity_label: str = "easy"
    path_length: int = -1
    path: List[str] = field(default_factory=list)
    # Exogenous supply info
    exogenous_node: str = ""
    exogenous_value: float = 0.0
    # Evidence (from perturbation dataset)
    evidence_sentence: str = ""
    evidence_doi: str = ""
    # Full steady-state dump (optional, populated when --full-state is used)
    steady_state_wt: Optional[Dict[str, float]] = None
    steady_state_perturbed: Optional[Dict[str, float]] = None
    steady_state_reference: Optional[Dict[str, float]] = None


# ============================================================================
# LOADERS
# ============================================================================

def load_equations(equations_path: str) -> AlgebraicNetwork:
    """
    Load network equations from algebraic_equations.json.

    Handles both list and dict formats:
    - List format: [{"node": "X", "activators": [...], ...}, ...]
    - Dict format: {"X": {"activators": [...], ...}, ...}
    """
    import light_io  # Light: read short-key/TOON files, expand to rich long-key form
    data = light_io.load(equations_path)

    equations = {}
    phenotype_node = None

    eq_data_list = data.get('equations', data)
    if isinstance(eq_data_list, dict) and 'equations' not in eq_data_list:
        eq_data_list = [
            {'node': node, **eq_info} for node, eq_info in eq_data_list.items()
        ]
    elif isinstance(eq_data_list, dict):
        eq_data_list = eq_data_list.get('equations', [])
        if isinstance(eq_data_list, dict):
            eq_data_list = [
                {'node': node, **eq_info} for node, eq_info in eq_data_list.items()
            ]

    for eq_data in eq_data_list:
        node = eq_data['node']
        node_type = eq_data.get('node_type', eq_data.get('type', 'GENE'))

        eq = Equation(
            node=node,
            node_type=node_type,
            activators=eq_data.get('activators', []),
            inhibitors=eq_data.get('inhibitors', []),
            exogenous_positive=eq_data.get('exogenous_positive', []),
            exogenous_negative=eq_data.get('exogenous_negative', [])
        )
        equations[node] = eq

        if node_type == 'PHENOTYPE':
            phenotype_node = node

    return AlgebraicNetwork(
        metadata=data.get('metadata', {}),
        equations=equations,
        phenotype_node=phenotype_node
    )


def infer_modifier_from_type(pert_type: str) -> float:
    """Infer gene_modifier from perturbation_type string."""
    pert_type = pert_type.lower().strip()

    if pert_type in ('ko', 'knockout', 'loss_of_function', 'lof', 'null'):
        return 0.0
    if pert_type in ('kd', 'knockdown', 'rnai', 'heterozygous', 'hypomorph'):
        return 0.5
    if pert_type in ('oe', 'overexpression', 'gain_of_function', 'gof'):
        return 2.0
    if 'double' in pert_type and 'ko' in pert_type:
        return 0.0
    if pert_type in ('treatment', 'environmental', 'wt', 'wild_type', 'exogenous'):
        return 1.0
    return 1.0


def normalise_comparison_baseline(value: Any) -> str:
    """
    Canonical comparison baseline.

    Any wild-type spelling ('WT', 'wt', ' Wild_Type ', 'wild-type') -> 'WT';
    every other value is stripped and lower-cased ('Mutant' -> 'mutant',
    'Epistasis' -> 'epistasis'). The validators branch on exactly 'WT' and
    'epistasis', so an unnormalised 'wild_type' used to fall through to the
    mutant-baseline branch.
    """
    s = str(value if value is not None else '').strip()
    if not s:
        return 'WT'
    low = s.lower().replace('-', '_')
    if low in ('wt', 'wild_type', 'wildtype'):
        return 'WT'
    return low


def environment_nodes(path: str) -> Set[str]:
    """IDs of the ENVIRONMENT nodes in a network.json or an equations file."""
    import light_io
    data = light_io.load(path)
    rows = data.get('nodes') or data.get('equations') or []
    if isinstance(rows, dict):
        rows = [{'node': k, **v} for k, v in rows.items()]
    return {r.get('id', r.get('node', r.get('name'))) for r in rows
            if isinstance(r, dict) and r.get('type', r.get('node_type')) == 'ENVIRONMENT'}


def load_perturbations(perturbations_path: str,
                       environment_nodes: Optional[Iterable[str]] = None) -> List[Perturbation]:
    """
    Load reconciled perturbation tests from JSON file.

    Handles multiple input formats and infers gene_modifier from
    perturbation_type when not explicitly provided. ``environment_nodes`` lets a
    ``cb: condition`` test keep a deficiency (``m`` < 1 on an ENVIRONMENT node) in its
    baseline; without it only ``exo`` counts as the condition.
    """
    environment_nodes = set(environment_nodes or ())
    import light_io  # Light: read short-key/TOON files, expand to rich long-key form
    data = light_io.load(perturbations_path)

    perturbations = []
    phenotype_node = data.get('metadata', {}).get('phenotype_node', 'Phenotype')

    pert_list = data.get('perturbations', data if isinstance(data, list) else [])

    for p_data in pert_list:
        if not isinstance(p_data, dict):
            continue

        # Build gene_modifiers dict
        gene_modifiers = {}
        network_gene = p_data.get('network_gene', p_data.get('gene'))
        in_network = p_data.get('in_network', True)

        if network_gene and in_network:
            if isinstance(network_gene, list):
                adj_mod = p_data.get('adjusted_modifier', {})
                if isinstance(adj_mod, dict):
                    gene_modifiers.update(adj_mod)
                else:
                    modifier = adj_mod if adj_mod is not None else p_data.get('gene_modifier')
                    if modifier is None:
                        pt = p_data.get('perturbation_type', '').lower()
                        modifier = infer_modifier_from_type(pt)
                    for g in network_gene:
                        gene_modifiers[g] = modifier
            else:
                modifier = p_data.get('adjusted_modifier')
                if modifier is None:
                    modifier = p_data.get('gene_modifier')
                if modifier is None:
                    pt = p_data.get('perturbation_type', '').lower()
                    modifier = infer_modifier_from_type(pt)
                gene_modifiers[network_gene] = modifier

        # Prefer network_gene_modifiers from reconciliation
        if 'network_gene_modifiers' in p_data and p_data['network_gene_modifiers']:
            gene_modifiers.update(p_data['network_gene_modifiers'])
        elif 'gene_modifiers' in p_data and p_data['gene_modifiers']:
            gene_modifiers.update(p_data['gene_modifiers'])

        if 'additional_genes_modifiers' in p_data:
            gene_modifiers.update(p_data['additional_genes_modifiers'])

        # Build exogenous_supply dict
        exogenous_supply = {}
        exo_data = p_data.get('exogenous_supply')
        if exo_data:
            if isinstance(exo_data, dict) and 'node' in exo_data:
                exogenous_supply[exo_data['node']] = exo_data.get('value', 1.0)
            elif isinstance(exo_data, dict):
                exogenous_supply.update(exo_data)

        adj_exo = p_data.get('adjusted_exogenous')
        if adj_exo and isinstance(adj_exo, dict):
            if 'node' in adj_exo:
                exogenous_supply[adj_exo['node']] = adj_exo.get('value', 1.0)
            else:
                exogenous_supply.update(adj_exo)

        # Determine comparison baseline
        comparison_baseline = normalise_comparison_baseline(
            p_data.get('comparison_baseline', 'WT'))
        pert_type = p_data.get('perturbation_type', '').lower()

        # Parse baseline_modifiers for epistasis tests
        baseline_modifiers = {}
        baseline_exogenous = {}
        if comparison_baseline == 'epistasis':
            bm = p_data.get('network_baseline_modifiers',
                            p_data.get('baseline_modifiers', {}))
            if bm:
                baseline_modifiers = {str(k): float(v) for k, v in bm.items()}
            be = p_data.get('baseline_exogenous', {})
            if be:
                if isinstance(be, dict) and 'node' in be:
                    baseline_exogenous = {be['node']: be.get('value', 1.0)}
                else:
                    baseline_exogenous = {str(k): float(v) for k, v in be.items()}

        # Mutant vs wild type, both under the test's condition: the baseline is wild type
        # under the same exo (the mirror of 'mutant', which drops the treatment instead),
        # and under the same deficiency, which is m < 1 on an ENVIRONMENT node (exo is additive).
        if comparison_baseline == 'condition':
            baseline_exogenous = dict(exogenous_supply)
            baseline_modifiers = {g: v for g, v in gene_modifiers.items() if g in environment_nodes}

        # ``be``: the supplied nodes the baseline shares — a condition both sides are under, when
        # the test also supplies a treatment (GABA under NaCl: condition baseline = wild type under
        # NaCl only; a rescue under NaCl: mutant baseline = the mutant under NaCl).
        be = p_data.get('baseline_exogenous') if comparison_baseline != 'epistasis' else None
        if isinstance(be, dict):
            baseline_exogenous = {str(k): float(v) for k, v in be.items()}
        # A treatment compared with no treatment under a condition held in m (GA3 under low chilling:
        # m {Chilling: 0.5}, exo {Gibberellin: 1.0}, no gene perturbed, no be): taking exo into the
        # baseline would compare the test with itself, so the baseline keeps the condition and drops the
        # treatment, the comparison's only reading (self_baseline).
        elif (comparison_baseline == 'condition' and exogenous_supply
              and not any(g not in environment_nodes for g, v in gene_modifiers.items() if v != 1.0)
              and any(g in environment_nodes for g, v in gene_modifiers.items() if v != 1.0)):
            baseline_exogenous = {}

        # For rescue with both gene modifier and exogenous, compare to mutant
        if comparison_baseline not in ('epistasis', 'condition'):
            if exogenous_supply and gene_modifiers:
                for gene, mod in gene_modifiers.items():
                    if mod != 1.0:
                        comparison_baseline = 'mutant'
                        break

            if 'ko+exogenous' in pert_type or 'rescue' in pert_type:
                comparison_baseline = 'mutant'

        # Infer perturbation type
        explicit_type = p_data.get('perturbation_type', '')
        if explicit_type:
            inferred_type = explicit_type
        elif gene_modifiers:
            mod = list(gene_modifiers.values())[0] if gene_modifiers else 1.0
            if mod == 0.0:
                inferred_type = 'knockout'
            elif mod >= 2.0:
                inferred_type = 'overexpression'
            elif 0.0 < mod < 1.0:
                inferred_type = 'knockdown'
            elif mod == 1.0 and exogenous_supply:
                inferred_type = 'treatment'
            else:
                inferred_type = 'other'
        elif exogenous_supply:
            inferred_type = 'treatment'
        else:
            inferred_type = 'knockout'

        # Evidence DOI: Light reconciled tests carry a flat ``doi`` (short key
        # ``d``) and no ``evidence`` object, so the old evidence-only lookup left
        # every evidence_doi empty. light_io.get_doi reads the flat field first
        # and falls back to a legacy ``evidence`` dict/list.
        evidence_doi = light_io.get_doi(p_data)
        evidence_sentence = ""
        evidence_data = p_data.get('evidence', {})
        if isinstance(evidence_data, dict):
            evidence_sentence = evidence_data.get('evidence_sentence', '')
        elif isinstance(evidence_data, list) and evidence_data:
            first = evidence_data[0]
            if isinstance(first, dict):
                evidence_sentence = first.get('evidence_sentence', '')
            elif isinstance(first, str) and not evidence_doi:
                evidence_doi = first  # legacy: list of bare DOI strings

        pert = Perturbation(
            test_id=p_data.get('test_id', p_data.get('id', f'test_{len(perturbations)+1}')),
            gene=p_data.get('gene', ''),
            network_gene=network_gene,
            perturbation_type=inferred_type,
            gene_modifiers=gene_modifiers,
            exogenous_supply=exogenous_supply,
            expected_direction=p_data.get('expected_direction', 'unchanged'),
            phenotype_node=p_data.get('phenotype_node', phenotype_node),
            comparison_baseline=comparison_baseline,
            in_network=in_network,
            additional_genes=p_data.get('additional_genes', []),
            baseline_modifiers=baseline_modifiers,
            baseline_exogenous=baseline_exogenous,
            evidence_sentence=evidence_sentence,
            evidence_doi=evidence_doi,
            flags=_flag_list(p_data.get('flags', p_data.get('fl'))),
            encoding_key=encoding_key(p_data),
        )
        perturbations.append(pert)

    return perturbations


def _flag_list(value: Any) -> List[str]:
    """``fl`` as a list of strings (a TOON cell or a hand edit may give one string)."""
    if value is None or value == '':
        return []
    if isinstance(value, (list, tuple)):
        return [str(f) for f in value]
    return [str(value)]


DUPLICATE_FLAG_PREFIX = 'duplicate_of:'

# The fields that make two tests the same experiment: (short key on disk, long key after
# light_io.load).
_ENCODING_FIELDS = (('m', 'gene_modifiers'), ('exo', 'exogenous_supply'),
                    ('cb', 'comparison_baseline'), ('bm', 'baseline_modifiers'),
                    ('ed', 'expected_direction'), ('be', 'baseline_exogenous'))


def encoding_key(test: Dict[str, Any]) -> str:
    """Everything the simulation and the scoring see: equal key = same experiment.

    The one definition of a duplicate encoding: m and bm without their 1.0 entries, exo, cb
    (normalised), ed (normalised) and be when given. Reads a test as stored (short keys) or as light_io.load expands it
    (long keys). encoding_checklist.py flags ``duplicate_of:`` with it and
    split_duplicates() checks every flag against it.
    """
    import light_io

    def value(short: str, long: str) -> Any:
        return test[short] if short in test else test.get(long)

    def as_dict(v: Any) -> Dict[str, Any]:
        return dict(v) if isinstance(v, dict) else {}

    def changed(v: Any) -> Dict[str, Any]:
        # a modifier of 1.0 is the wild-type level, no change to the simulation: an ENVIRONMENT
        # node at its wild-type condition (``wt``) does not make a test a different experiment
        return {k: x for k, x in as_dict(v).items() if x != 1.0}

    m, exo, cb, bm, ed, be = (value(s, l) for s, l in _ENCODING_FIELDS)
    key = [changed(m), as_dict(exo), normalise_comparison_baseline('WT' if cb is None else cb),
           changed(bm), light_io.normalise_direction(ed)]
    if be is not None:
        key.append(as_dict(be))
    return json.dumps(key, sort_keys=True)


def id_order(test_id: Any) -> str:
    """The test-ID order ("ID order" = string sort): encoding_checklist.py keeps the lowest
    ID of a duplicate group, so a duplicate always points to an earlier ID."""
    return str(test_id if test_id is not None else '')


def split_duplicates(perts: List[Perturbation]) -> Tuple[List[Perturbation], List[str]]:
    """
    Separate duplicate encodings from the tests to score.

    encoding_checklist.py flags a test ``duplicate_of:<id>`` when its m, exo, cb,
    bm and ed equal those of a lower-ID test: the same simulation with the same
    expected direction, which would otherwise be counted twice. A flag is honoured
    only when <id> is in ``perts``, sorts before the test's own id (id_order) and has
    the same encoding_key; any other flag (hand-written, stale, or one of a mutual
    pair) is ignored and the test is scored, so a flag can never drop an experiment
    that is not scored elsewhere. Returns (tests to score, in order; ids of the
    duplicates left out). Duplicates are reported as ``metrics['duplicate_tests']``,
    not as skipped tests.
    """
    by_id = {p.test_id: p for p in perts}
    keep: List[Perturbation] = []
    duplicates: List[str] = []
    for p in perts:
        originals = [by_id.get(f[len(DUPLICATE_FLAG_PREFIX):]) for f in p.flags
                     if f.startswith(DUPLICATE_FLAG_PREFIX)]
        if any(o is not None and id_order(o.test_id) < id_order(p.test_id)
               and o.encoding_key == p.encoding_key for o in originals):
            duplicates.append(p.test_id)
        else:
            keep.append(p)
    return keep, duplicates


def simulation_states(p: Perturbation) -> Tuple[Tuple[Dict[str, float], Dict[str, float]], ...]:
    """(baseline, perturbed) as (gene modifiers, exogenous supply), in the order
    ``Validator.run_perturbation`` chooses them, with modifiers of 1.0 and supplies of 0 left out."""
    cb = p.comparison_baseline
    if cb in ('WT', 'wt'):
        base = ({}, {})
    elif cb == 'condition' or (cb == 'epistasis' and p.baseline_modifiers):
        base = (p.baseline_modifiers or {}, p.baseline_exogenous or {})
    else:
        base = (p.gene_modifiers, p.baseline_exogenous or {})
    pert = (p.gene_modifiers, p.exogenous_supply)
    norm = lambda s: ({k: v for k, v in s[0].items() if v != 1.0},          # noqa: E731
                      {k: v for k, v in s[1].items() if v != 0.0})
    return norm(base), norm(pert)


def simulation_key(p: Perturbation) -> str:
    """What the validators simulate for a test (simulation_states) and its phenotype node. Two tests
    with the same key get the same prediction from any network and any parameters."""
    base, pert = simulation_states(p)
    return json.dumps([base, pert, p.phenotype_node], sort_keys=True)


def self_baseline(p: Perturbation) -> bool:
    """The test's baseline, as the validators build it, is its own perturbed state: it is "no change"
    under any network (a rescue by a second mutation written as a mutant comparison without a
    treatment, a mutant under a changed condition compared with itself, an epistasis test without a
    baseline mutant, a test with nothing encoded)."""
    base, pert = simulation_states(p)
    return base == pert


def split_self_baseline(perts: List[Perturbation]) -> Tuple[List[Perturbation], List[str]]:
    """Separate the tests compared with themselves (self_baseline) from the tests to score. They say
    nothing about any network, so they are left out of scoring and listed in
    ``metrics['self_baseline_tests']``; encoding_checklist.py flags them for re-encoding.
    Returns (tests to score, in order; the ids left out)."""
    keep = [p for p in perts if not self_baseline(p)]
    return keep, [p.test_id for p in perts if self_baseline(p)]


def split_conflicts(perts: List[Perturbation]) -> Tuple[List[Perturbation], List[Dict[str, Any]]]:
    """
    Separate conflicting tests from the tests to score.

    Tests with the same ``simulation_key`` but different expected directions (one paper
    reports up, another no change) get the same prediction, so at least one of them misfits
    whatever the network: no model can fit the set. Each such set is left out of scoring and
    reported once, as ``{"tests": [ids], "directions": {id: direction}}`` in
    ``metrics['conflicting_tests']``. Decided from the tests alone, before any simulation.
    Returns (tests to score, in order; the conflicting sets).
    """
    groups: Dict[str, List[Perturbation]] = {}
    for p in perts:
        groups.setdefault(simulation_key(p), []).append(p)
    out = {k: g for k, g in groups.items() if len({q.expected_direction for q in g}) > 1}
    dropped = {q.test_id for g in out.values() for q in g}
    sets = [{"tests": [q.test_id for q in g], "directions": {q.test_id: q.expected_direction for q in g}}
            for g in out.values()]
    return [p for p in perts if p.test_id not in dropped], sets


def find_equations_path(network_dir: str) -> Optional[Path]:
    """Find equations file in a network directory."""
    base = Path(network_dir)
    path = base / 'network' / 'algebraic_equations.json'
    return path if path.exists() else None


def find_perturbations_path(network_dir: str) -> Optional[Path]:
    """Find perturbations file in a network directory (prefer reconciled)."""
    base = Path(network_dir)
    reconciled = base / 'data' / 'reconciled_perturbation_dataset.json'
    if reconciled.exists():
        return reconciled
    fallback = base / 'data' / 'perturbation_dataset.json'
    return fallback if fallback.exists() else None


# ============================================================================
# DIRECTION CLASSIFICATION
# ============================================================================

def held_out_ids(network_dir: Any) -> Set[str]:
    """Test IDs of the held-back fifth (``data/holdout.json``, written by builder_tests.py);
    empty when the network has none."""
    path = Path(network_dir) / "data" / "holdout.json"
    try:
        return set(json.loads(path.read_text(encoding="utf-8")).get("held_out", []))
    except (OSError, ValueError, AttributeError):
        return set()


def ungrounded_selection_ids(network_dir: Any, tests_path: Any = None) -> Set[str]:
    """Keep independently unsupported observations out of parameter selection."""
    import light_io
    path = Path(network_dir) / "data"
    excluded = set()
    raw = path / "perturbation_dataset.json"
    if raw.exists():
        rows = light_io.read_raw(str(raw), "perturbation_dataset").get("perturbations", [])
        excluded.update(row["id"] for row in rows if row.get("v") == "q")
    tests = Path(tests_path) if tests_path is not None else path / "reconciled_perturbation_dataset.json"
    if tests.exists():
        rows = light_io.read_raw(str(tests), "reconciled").get("perturbations", [])
        excluded.update(row["id"] for row in rows if "evidence_ungrounded" in (row.get("fl") or []))
        excluded.intersection_update(row["id"] for row in rows)
    return excluded


def selection_fit(report: Dict[str, Any], held: Set[str], excluded: Optional[Set[str]] = None) -> float:
    """Choose parameters on grounded, visible changed observations only.

    If no changed observations remain, use the eligible unchanged observations.
    Never use held-back or ungrounded results to break an empty training set.
    """
    blocked = held | (excluded or set())
    rows = [r for r in report.get("detailed_results") or [] if r.get("test_id") not in blocked]
    changed = [r for r in rows if r.get("expected_direction") in ("increased", "decreased")]
    rows = changed or rows
    if not rows:
        if blocked:
            raise ValueError("No eligible visible observations for parameter selection.")
        m = report.get("metrics") or {}
        return float(m.get("changed_fit") if m.get("changed_fit") is not None else m["overall_accuracy"])
    return 100.0 * sum(bool(r.get("correct")) for r in rows) / len(rows)


def classify_direction(ratio: float, threshold: float = DIRECTION_THRESHOLD) -> str:
    """
    Classify direction from a ratio (perturbed/baseline).

    Args:
        ratio: perturbed_value / baseline_value
        threshold: +-threshold for unchanged classification
                   (default DIRECTION_THRESHOLD = 0.01 = 1%)

    Returns:
        "increased", "decreased", or "unchanged"
    """
    if ratio > 1.0 + threshold:
        return 'increased'
    elif ratio < 1.0 - threshold:
        return 'decreased'
    else:
        return 'unchanged'


def safe_log2(x: float) -> float:
    """Compute log2 safely, handling zero and negative values."""
    if x <= 0:
        return float('-inf')
    return math.log2(x)


# ============================================================================
# COMPLEXITY & PATH LENGTH SCORING
# ============================================================================

def score_perturbation_complexity(pert: Perturbation) -> Tuple[int, str]:
    """
    Count total modifications: gene modifiers != 1.0 + exogenous treatments.

    Returns:
        (score, label) where label is "easy" (1), "medium" (2), or "hard" (3+)
    """
    score = 0
    for mod in pert.gene_modifiers.values():
        if mod != 1.0:
            score += 1
    score += len(pert.exogenous_supply)

    if score <= 0:
        score = 1  # Minimum score

    if score == 1:
        label = "easy"
    elif score == 2:
        label = "medium"
    else:
        label = "hard"

    return score, label


def measure_path_length(edges: List[Tuple[str, str]], perturbed_nodes: List[str],
                        phenotype_node: str) -> Tuple[int, List[str]]:
    """
    Compute shortest path from any perturbed node to phenotype using BFS.

    Args:
        edges: List of (source, target) tuples
        perturbed_nodes: List of perturbed node names
        phenotype_node: Target phenotype node

    Returns:
        (shortest_path_length, path_as_list)
        Returns (-1, []) if no path exists
    """
    # Build adjacency list
    adj: Dict[str, List[str]] = {}
    for src, tgt in edges:
        adj.setdefault(src, []).append(tgt)

    best_length = -1
    best_path: List[str] = []

    for start in perturbed_nodes:
        # BFS from start to phenotype_node
        if start == phenotype_node:
            return 0, [start]

        visited = {start}
        queue = [(start, [start])]

        while queue:
            node, path = queue.pop(0)
            for neighbor in adj.get(node, []):
                if neighbor == phenotype_node:
                    found_path = path + [neighbor]
                    found_len = len(found_path) - 1
                    if best_length == -1 or found_len < best_length:
                        best_length = found_len
                        best_path = found_path
                    break
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append((neighbor, path + [neighbor]))

    return best_length, best_path


def collect_unknown_modifier_nodes(
    perturbations: List[Perturbation],
    results: List[TestResult],
    network_nodes,
) -> Dict[str, List[str]]:
    """
    For every *scored* test, list perturbed/treated node names that are not
    network nodes.

    The validators score a test as soon as ONE of its perturbed nodes is in the
    network and silently ignore the rest, so a double mutant with an unmapped
    partner is effectively scored as a single mutant. This makes that visible.

    Returns {test_id: sorted unknown node names}; tests with none are omitted.
    """
    scored = {r.test_id for r in results}
    nodes = set(network_nodes)
    out: Dict[str, List[str]] = {}
    for pert in perturbations:
        if pert.test_id not in scored:
            continue
        keys = list(pert.gene_modifiers) + list(pert.exogenous_supply)
        unknown = sorted({k for k in keys if k not in nodes})
        if unknown:
            out[pert.test_id] = unknown
    return out


# ============================================================================
# METRICS CALCULATION
# ============================================================================

def calculate_metrics(
    results: List[TestResult],
    n_nodes: int | None = None,
    n_edges: int | None = None,
    *,
    skipped_tests: Optional[List[str]] = None,
    unknown_modifier_nodes: Optional[Dict[str, List[str]]] = None,
    reference_threshold: Optional[float] = REFERENCE_THRESHOLD,
    duplicate_tests: Optional[List[str]] = None,
    conflicting_tests: Optional[List[Dict[str, Any]]] = None,
    self_baseline_tests: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Calculate comprehensive validation metrics from test results.

    Returns dict with: changed_fit (the headline fit, percent), unchanged_fit,
    overall_accuracy (fit on all scored tests), cohens_kappa, mcc
    (multiclass Gorodkin R_K), per_class, confusion_matrix,
    by_perturbation_type, convergence_rate, and:

      changed_fit                 percent correct, at the direction threshold, of
                                  tests whose phenotype changed (expected
                                  'increased' or 'decreased'); the reported fit.
                                  None if there are no such tests.
      changed_correct, changed_total
      unchanged_fit               percent correct of tests expected 'unchanged',
                                  reported beside the headline: whether a test
                                  counts as unchanged depends on the threshold.
                                  None if there are no such tests.
      unchanged_correct, unchanged_total

      fit_at_reference_threshold  percent correct when each ratio is
                                  re-classified at ``reference_threshold``
                                  (0.05); None when reference_threshold is
                                  None (RWR: its ratio is a pseudo-ratio).
      direction_only_fit          percent of tests expected 'increased' or
                                  'decreased' whose ratio moves that way
                                  (ratio > 1 / ratio < 1), ignoring the
                                  threshold; None if there are no such tests.
      skipped_tests               test ids the validator did not score.
      duplicate_tests             test ids not scored because they duplicate
                                  another test's encoding (split_duplicates).
      conflicting_tests           sets of tests not scored because they share a
                                  simulation but not an expected direction
                                  (split_conflicts): {"tests", "directions"}.
      self_baseline_tests         test ids not scored because their baseline is
                                  their own perturbed state (split_self_baseline).
      unknown_modifier_nodes      {test_id: [node, ...]} for scored tests that
                                  also perturb nodes absent from the network.

    If ``n_nodes`` and ``n_edges`` are provided, the returned dict also
    includes the FLASH-P Rigor Score (FRS) and a tiered-rigor sub-dict
    (quality + scope + rigor). See rigor_score.py for full documentation.
    """
    if not results:
        return {"error": "No results to calculate metrics"}

    total = len(results)
    correct = sum(1 for r in results if r.correct)
    accuracy = (correct / total * 100) if total > 0 else 0.0

    # Confusion matrix
    labels = ['increased', 'decreased', 'unchanged']
    matrix = [[0, 0, 0], [0, 0, 0], [0, 0, 0]]
    label_to_idx = {l: i for i, l in enumerate(labels)}

    for r in results:
        exp_idx = label_to_idx.get(r.expected_direction, 2)
        pred_idx = label_to_idx.get(r.predicted_direction, 2)
        matrix[exp_idx][pred_idx] += 1

    # Per-class metrics
    per_class = {}
    for i, label in enumerate(labels):
        tp = matrix[i][i]
        fp = sum(matrix[j][i] for j in range(3) if j != i)
        fn = sum(matrix[i][j] for j in range(3) if j != i)

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
        support = sum(matrix[i])

        per_class[label] = {
            'precision': round(precision, 4),
            'recall': round(recall, 4),
            'f1': round(f1, 4),
            'support': support
        }

    # Cohen's Kappa
    observed_agreement = correct / total if total > 0 else 0
    expected_agreement = 0.0
    for i in range(3):
        row_sum = sum(matrix[i])
        col_sum = sum(matrix[j][i] for j in range(3))
        expected_agreement += (row_sum * col_sum) / (total * total) if total > 0 else 0

    kappa = ((observed_agreement - expected_agreement) /
             (1 - expected_agreement)) if (1 - expected_agreement) != 0 else 0.0

    # Multiclass MCC: Gorodkin (2004) R_K, computed from the whole K x K
    # confusion matrix. The former mean of one-vs-rest MCCs is not the
    # multiclass MCC; it dropped classes with a zero denominator (e.g. a class
    # that is never predicted) and so overstated agreement.
    #   R_K = (c*s - sum_k p_k*t_k) / sqrt((s^2 - sum_k p_k^2) * (s^2 - sum_k t_k^2))
    # c = correct, s = total, t_k = expected count of class k, p_k = predicted count.
    t_k = [sum(matrix[i]) for i in range(3)]
    p_k = [sum(matrix[j][i] for j in range(3)) for i in range(3)]
    mcc_num = correct * total - sum(p * t for p, t in zip(p_k, t_k))
    mcc_den = math.sqrt((total * total - sum(p * p for p in p_k)) *
                        (total * total - sum(t * t for t in t_k)))
    mcc = mcc_num / mcc_den if mcc_den > 0 else 0.0

    # Fit re-scored at the reference threshold (comparability with 0.05-era runs)
    if reference_threshold is None:
        fit_at_reference = None
    else:
        ref_correct = sum(
            1 for r in results
            if classify_direction(r.ratio, reference_threshold) == r.expected_direction
        )
        fit_at_reference = round(ref_correct / total * 100, 1)

    # Direction-only fit: sign agreement on tests with an up/down expectation
    directional = [r for r in results
                   if r.expected_direction in ('increased', 'decreased')]
    if directional:
        moved = sum(
            1 for r in directional
            if (r.expected_direction == 'increased' and r.ratio > 1.0)
            or (r.expected_direction == 'decreased' and r.ratio < 1.0)
        )
        direction_only_fit = round(moved / len(directional) * 100, 1)
    else:
        direction_only_fit = None

    # Headline fit on tests whose phenotype changed; unchanged tests reported apart
    changed = [r for r in results if r.expected_direction in ('increased', 'decreased')]
    unchanged = [r for r in results if r.expected_direction not in ('increased', 'decreased')]
    changed_correct = sum(1 for r in changed if r.correct)
    unchanged_correct = sum(1 for r in unchanged if r.correct)

    # By perturbation type
    by_type: Dict[str, Dict[str, Any]] = {}
    for r in results:
        ptype = r.perturbation_type
        if ptype not in by_type:
            by_type[ptype] = {'correct': 0, 'total': 0}
        by_type[ptype]['total'] += 1
        if r.correct:
            by_type[ptype]['correct'] += 1

    for ptype, data in by_type.items():
        data['accuracy'] = round(data['correct'] / data['total'] * 100, 1) if data['total'] > 0 else 0.0

    # Convergence stats
    non_converged = sum(1 for r in results if not r.converged)

    out = {
        'changed_fit': round(changed_correct / len(changed) * 100, 1) if changed else None,
        'changed_correct': changed_correct,
        'changed_total': len(changed),
        'unchanged_fit': round(unchanged_correct / len(unchanged) * 100, 1) if unchanged else None,
        'unchanged_correct': unchanged_correct,
        'unchanged_total': len(unchanged),
        'overall_accuracy': round(accuracy, 1),
        'correct': correct,
        'total': total,
        'cohens_kappa': round(kappa, 4),
        'mcc': round(mcc, 4),
        'per_class': per_class,
        'confusion_matrix': {
            'labels': labels,
            'matrix': matrix
        },
        'by_perturbation_type': by_type,
        'non_converged': non_converged,
        'convergence_rate': round((total - non_converged) / total * 100, 1) if total > 0 else 0.0,
        'fit_at_reference_threshold': fit_at_reference,
        'direction_only_fit': direction_only_fit,
        'skipped_tests': list(skipped_tests or []),
        'duplicate_tests': list(duplicate_tests or []),
        'conflicting_tests': [dict(c) for c in (conflicting_tests or [])],
        'self_baseline_tests': list(self_baseline_tests or []),
        'unknown_modifier_nodes': {k: list(v) for k, v in (unknown_modifier_nodes or {}).items()},
    }

    # Kappa 95% CI (always computed; doesn't need network counts)
    try:
        from rigor_score import compute_kappa_ci, kappa_band_label
        kappa_lo, kappa_hi = compute_kappa_ci(matrix)
        out['kappa_ci_lower'] = kappa_lo
        out['kappa_ci_upper'] = kappa_hi
        out['kappa_band'] = kappa_band_label(kappa)
    except Exception:  # pragma: no cover — keep metrics usable even if import fails
        pass

    # FLASH-P Rigor Score + Difficulty-Adjusted Rigor Score + Stratified
    if n_nodes is not None and n_edges is not None:
        from rigor_score import (
            compute_frs, compute_dars, band_label,
            compute_stratified_metrics,
        )
        # Mean path length (Tier 2 scope)
        single_gene_paths = [
            r.path_length for r in results
            if getattr(r, 'path_length', None) not in (None, -1)
        ]
        mean_path = (
            round(sum(single_gene_paths) / len(single_gene_paths), 2)
            if single_gene_paths else None
        )

        # Per-test complexity scores (1=easy, 2=medium, 3+=hard)
        complexity_scores = [
            getattr(r, 'complexity_score', 1) or 1 for r in results
        ]
        t_effective = sum(complexity_scores)

        frs = compute_frs(kappa, total, n_nodes, n_edges)
        dars = compute_dars(kappa, complexity_scores, n_nodes, n_edges)

        out['rigor_score'] = frs
        out['rigor_band'] = band_label(frs)
        out['dars'] = dars
        out['dars_band'] = band_label(dars)
        out['tier2_scope'] = {
            'n_nodes': n_nodes,
            'n_edges': n_edges,
            'n_tests': total,
            't_effective': t_effective,
            'mean_path_length': mean_path,
        }

        # Stratified per-complexity reporting
        results_labels = [
            (r.expected_direction, r.predicted_direction,
             getattr(r, 'complexity_score', 1) or 1)
            for r in results
        ]
        out['stratified'] = compute_stratified_metrics(results_labels)

    return out


def bootstrap_confidence_intervals(results: List[TestResult], n_bootstrap: int = 1000,
                                    confidence: float = 0.95, seed: int = 42) -> Dict[str, Any]:
    """
    Compute bootstrap confidence intervals for accuracy, kappa, and MCC.

    Args:
        results: List of TestResult objects
        n_bootstrap: Number of bootstrap samples
        confidence: Confidence level (default 0.95 = 95%)
        seed: Random seed for reproducibility

    Returns:
        Dict with CI for accuracy, kappa, mcc
    """
    if not results:
        return {}

    rng = random.Random(seed)
    n = len(results)
    alpha = 1 - confidence

    acc_samples = []
    kappa_samples = []
    mcc_samples = []

    for _ in range(n_bootstrap):
        sample = [rng.choice(results) for _ in range(n)]
        metrics = calculate_metrics(sample)
        acc_samples.append(metrics['overall_accuracy'])
        kappa_samples.append(metrics['cohens_kappa'])
        mcc_samples.append(metrics['mcc'])

    def ci(samples):
        s = sorted(samples)
        lo = s[int(alpha / 2 * len(s))]
        hi = s[int((1 - alpha / 2) * len(s))]
        return round(lo, 2), round(hi, 2)

    return {
        'accuracy_ci': ci(acc_samples),
        'kappa_ci': ci(kappa_samples),
        'mcc_ci': ci(mcc_samples),
        'n_bootstrap': n_bootstrap,
        'confidence_level': confidence,
        'seed': seed,
    }


# ============================================================================
# CSV EXPORT
# ============================================================================

def export_results_csv(results: List[TestResult], output_path: str) -> None:
    """
    Export validation results to CSV for supplementary material.

    Columns: test_id, gene, perturbation_type, gene_modifier, wt_value,
    perturbed_value, comparison_baseline, comparison_baseline_value, ratio,
    log2fc, direction_threshold, predicted, expected, correct,
    complexity_score, complexity_label, path_length, evidence_doi
    """
    fieldnames = [
        'test_id', 'gene', 'perturbation_type', 'gene_modifier',
        'exogenous_node', 'exogenous_value',
        'wt_value', 'perturbed_value', 'comparison_baseline',
        'comparison_baseline_value', 'ratio', 'log2_fold_change',
        'direction_threshold', 'predicted_direction', 'expected_direction',
        'correct', 'phenotype_node', 'complexity_score', 'complexity_label',
        'path_length', 'converged', 'iterations', 'evidence_doi',
    ]

    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow({
                'test_id': r.test_id,
                'gene': r.gene,
                'perturbation_type': r.perturbation_type,
                'gene_modifier': round(r.gene_modifier, 4),
                'exogenous_node': r.exogenous_node or '',
                'exogenous_value': round(r.exogenous_value, 4) if r.exogenous_value else '',
                'wt_value': round(r.wt_value, 6),
                'comparison_baseline_value': round(r.comparison_baseline_value, 6),
                'comparison_baseline': r.comparison_baseline,
                'perturbed_value': round(r.perturbed_value, 6),
                'comparison_baseline': r.comparison_baseline,
                'comparison_baseline_value': round(r.comparison_baseline_value, 6),
                'ratio': round(r.ratio, 6) if math.isfinite(r.ratio) else 'NA',
                'log2_fold_change': round(r.log2_fold_change, 4) if math.isfinite(r.log2_fold_change) else 'NA',
                'direction_threshold': r.direction_threshold,
                'predicted_direction': r.predicted_direction,
                'expected_direction': r.expected_direction,
                'correct': r.correct,
                'phenotype_node': r.phenotype_node,
                'complexity_score': r.complexity_score,
                'complexity_label': r.complexity_label,
                'path_length': r.path_length if r.path_length >= 0 else 'NA',
                'converged': r.converged,
                'iterations': r.iterations,
                'evidence_doi': r.evidence_doi,
            })


def export_steady_state_dump(results: List[TestResult], output_path: str) -> None:
    """
    Export full steady-state node values for each perturbation test.
    Only includes tests where steady_state data is available.
    """
    dump = []
    for r in results:
        if r.steady_state_wt is not None or r.steady_state_perturbed is not None:
            entry = {
                'test_id': r.test_id,
                'gene': r.gene,
                'perturbation_type': r.perturbation_type,
                'phenotype_node': r.phenotype_node,
                'steady_state_values': {
                    'WT': {k: round(v, 6) for k, v in (r.steady_state_wt or {}).items()},
                    'reference': {k: round(v, 6) for k, v in (r.steady_state_reference or {}).items()},
                    'perturbed': {k: round(v, 6) for k, v in (r.steady_state_perturbed or {}).items()},
                },
                'perturbed_value': round(r.perturbed_value, 6),
                'wt_value': round(r.wt_value, 6),
                'ratio': round(r.ratio, 6) if math.isfinite(r.ratio) else None,
                'predicted_direction': r.predicted_direction,
                'expected_direction': r.expected_direction,
                'correct': r.correct,
            }
            dump.append(entry)

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(dump, f, indent=2)


# ============================================================================
# RESULT FORMATTING
# ============================================================================

def format_detailed_result(r: TestResult) -> Dict[str, Any]:
    """
    Format a TestResult into a v1.0 schema-compliant dict.

    All fields are ALWAYS present (no conditional inclusion).
    Matches the DetailedResult schema in Agent/shared/schemas/validation.py.
    """
    return {
        'test_id': r.test_id,
        'gene': r.gene,
        'perturbation_type': r.perturbation_type,
        'gene_modifier': round(r.gene_modifier, 4),
        'wt_value': round(r.wt_value, 6),
        'perturbed_value': round(r.perturbed_value, 6),
        'comparison_baseline': r.comparison_baseline,
        'comparison_baseline_value': round(r.comparison_baseline_value, 6),
        # ratio = inf (baseline phenotype 0) and log2FC = +-inf are not valid
        # JSON; write null instead of the non-standard Infinity token.
        'ratio': round(r.ratio, 6) if math.isfinite(r.ratio) else None,
        'log2_fold_change': round(r.log2_fold_change, 4) if math.isfinite(r.log2_fold_change) else None,
        'direction_threshold': r.direction_threshold,
        'predicted_direction': r.predicted_direction,
        'expected_direction': r.expected_direction,
        'correct': r.correct,
        'phenotype_node': r.phenotype_node,
        'converged': r.converged,
        'iterations': r.iterations,
        'complexity_score': r.complexity_score,
        'complexity_label': r.complexity_label,
        'path_length': r.path_length if r.path_length >= 0 else None,
        'path': r.path if r.path else [],
        'evidence_doi': (r.evidence_doi if isinstance(r.evidence_doi, str)
                         else r.evidence_doi.get('doi', r.evidence_doi.get('source', {}).get('doi', ''))
                         if isinstance(r.evidence_doi, dict) else '') or '',
        'exogenous_node': r.exogenous_node or None,
        'exogenous_value': r.exogenous_value if r.exogenous_value else None,
    }


def build_validation_report(
    *,
    network_name: str,
    phenotype: str,
    species: str,
    method: str,
    parameters: Dict[str, Any],
    results: List[TestResult],
    total_perturbations: int,
    skipped: int,
    total_equations: Optional[int] = None,
    equation_mode: Optional[str] = None,
    equation_spec: Optional[Dict[str, Any]] = None,
    hill_formulas: Optional[Dict[str, str]] = None,
    best_alpha: Optional[float] = None,
    n_nodes: Optional[int] = None,
    n_edges: Optional[int] = None,
    skipped_tests: Optional[List[str]] = None,
    unknown_modifier_nodes: Optional[Dict[str, List[str]]] = None,
    reference_threshold: Optional[float] = REFERENCE_THRESHOLD,
    duplicate_tests: Optional[List[str]] = None,
    conflicting_tests: Optional[List[Dict[str, Any]]] = None,
    self_baseline_tests: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Build a v1.0 schema-compliant validation report dict.

    Matches ValidationResultsFile schema in Agent/shared/schemas/validation.py.
    Used by all three validators (algebraic, ODE, RWR).

    When ``n_nodes`` and ``n_edges`` are provided, the returned metrics block
    includes the FLASH-P Rigor Score (FRS) and tiered-rigor sub-dict.
    """
    metrics = calculate_metrics(
        results, n_nodes=n_nodes, n_edges=n_edges,
        skipped_tests=skipped_tests,
        unknown_modifier_nodes=unknown_modifier_nodes,
        reference_threshold=reference_threshold,
        duplicate_tests=duplicate_tests,
        conflicting_tests=conflicting_tests,
        self_baseline_tests=self_baseline_tests,
    )

    report = {
        'flash_p_version': get_version(),
        'network': network_name,
        'phenotype': phenotype,
        'species': species,
        'method': method,
        'equation_mode': equation_mode,
        'equation_spec': equation_spec,
        'parameters': parameters,
        'summary': {
            'total_perturbations': total_perturbations,
            'tested': len(results),
            'skipped': skipped,
        },
        'metrics': metrics,
        'detailed_results': [format_detailed_result(r) for r in results],
    }

    if total_equations is not None:
        report['summary']['total_equations'] = total_equations
    if hill_formulas is not None:
        report['hill_formulas'] = hill_formulas
    if best_alpha is not None:
        report['best_alpha'] = best_alpha

    return report


# ============================================================================
# SELF-TEST
# ============================================================================

if __name__ == '__main__':
    print("validation_common.py - Self Test")
    print("=" * 60)

    # Test classify_direction
    assert classify_direction(1.2, 0.05) == 'increased'
    assert classify_direction(0.8, 0.05) == 'decreased'
    assert classify_direction(1.02, 0.05) == 'unchanged'
    print("classify_direction: PASS")

    # Test complexity scoring
    p = Perturbation(
        test_id="test1", gene="BRC1", network_gene="BRC1",
        perturbation_type="knockout", gene_modifiers={"BRC1": 0.0},
        exogenous_supply={}, expected_direction="increased",
        phenotype_node="Branch_Number", comparison_baseline="WT",
        in_network=True
    )
    score, label = score_perturbation_complexity(p)
    assert score == 1 and label == "easy"
    print("score_perturbation_complexity: PASS")

    # Test path length
    edges = [("A", "B"), ("B", "C"), ("C", "D"), ("A", "D")]
    length, path = measure_path_length(edges, ["A"], "D")
    assert length == 1  # direct edge A->D
    assert path == ["A", "D"]
    print("measure_path_length: PASS")

    # Test metrics on mock results
    mock_results = [
        TestResult(test_id=f"t{i}", gene="X", perturbation_type="knockout",
                   gene_modifier=0.0, wt_value=1.0, perturbed_value=2.0,
                   comparison_baseline="WT", comparison_baseline_value=1.0,
                   ratio=2.0, log2_fold_change=1.0, direction_threshold=0.05,
                   predicted_direction="increased", expected_direction="increased",
                   correct=True, phenotype_node="P", converged=True, iterations=10)
        for i in range(8)
    ] + [
        TestResult(test_id="t_fail", gene="Y", perturbation_type="knockout",
                   gene_modifier=0.0, wt_value=1.0, perturbed_value=0.5,
                   comparison_baseline="WT", comparison_baseline_value=1.0,
                   ratio=0.5, log2_fold_change=-1.0, direction_threshold=0.05,
                   predicted_direction="decreased", expected_direction="increased",
                   correct=False, phenotype_node="P", converged=True, iterations=10)
    ] + [
        TestResult(test_id="t_dec", gene="Z", perturbation_type="overexpression",
                   gene_modifier=2.0, wt_value=1.0, perturbed_value=0.3,
                   comparison_baseline="WT", comparison_baseline_value=1.0,
                   ratio=0.3, log2_fold_change=-1.74, direction_threshold=0.05,
                   predicted_direction="decreased", expected_direction="decreased",
                   correct=True, phenotype_node="P", converged=True, iterations=10)
    ]

    metrics = calculate_metrics(mock_results)
    assert metrics['overall_accuracy'] == 90.0
    print(f"calculate_metrics: PASS (fit={metrics['overall_accuracy']}%)")

    # Test bootstrap
    ci = bootstrap_confidence_intervals(mock_results, n_bootstrap=100)
    print(f"bootstrap_confidence_intervals: PASS (fit CI={ci['accuracy_ci']})")

    print("\nAll self-tests passed.")
