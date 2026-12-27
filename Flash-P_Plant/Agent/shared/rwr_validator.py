#!/usr/bin/env python3
"""
================================================================================
RWR VALIDATOR - Random Walk with Restart (Signed Propagation)
================================================================================

Validates network accuracy by simulating perturbations using Random Walk with
Restart (RWR) for signed directed graphs. This is a PLUGIN validator that can
be used alongside the main flashp_validator.py (algebraic rules).

USAGE:
    python rwr_validator.py <network_dir>
    python rwr_validator.py <network_dir> --alpha 0.9 --threshold 0.05
    python rwr_validator.py <network_dir> --csv
    python rwr_validator.py <network_dir> --full-state
    python rwr_validator.py <network_dir> --iteration N [--sensitivity]
    python rwr_validator.py --all

EXAMPLES:
    python rwr_validator.py flowering_time_arabidopsis_network
    python rwr_validator.py shoot_branching_rice_network --alpha 0.7
    python rwr_validator.py shoot_branching_rice_network --csv --full-state
    python rwr_validator.py --all

INPUT FILES REQUIRED:
    <network_dir>/network/network.json  (for edge signs)
    <network_dir>/data/reconciled_perturbation_dataset.json

OUTPUT FILES CREATED:
    <network_dir>/validation/rwr_validation_results.json
    <network_dir>/validation/rwr_validation_results.csv       (with --csv)
    <network_dir>/validation/rwr_steady_state_dump.json       (with --full-state)

--iteration N reads refinement/iteration_N/network_snapshot.json,
equations_snapshot.json (node set) and the iteration's tests snapshot, and
writes every output above into refinement/iteration_N/. It takes exactly one
<network_dir>; with --all, or a missing N, it exits 2.

================================================================================
RANDOM WALK WITH RESTART (Signed Propagation)
================================================================================

Initial Signals (based on perturbation type):
- Knockout (KO): signal = -1.0 (negative impact)
- Knockdown (KD): signal = -0.5 (partial negative impact)
- Overexpression (OE): signal = +1.0 (positive impact)
- Wild-type (WT): signal = 0.0 (no perturbation)

Signal Propagation:
    signal[node] = alpha * mean(sign * signal[regulator]) + (1 - alpha) * initial_signal

Where:
- alpha = restart probability (default 0.85)
- sign = +1 for activation edges, -1 for inhibition edges
- Signals propagate from perturbed genes through the network topology

Direction Classification:
- signal > threshold: "increased"
- signal < -threshold: "decreased"
- otherwise: "unchanged"

Default Parameters:
- alpha = 0.85          (restart probability - higher = more signal propagation)
- threshold = 0.00001   (signal magnitude for direction classification)
- max_iterations = 50   (convergence limit)
- convergence_tol = 0.0001  (when to stop iterating)

================================================================================
KEY DIFFERENCES FROM ALGEBRAIC METHOD
================================================================================

| Aspect | Algebraic | Random Walk |
|--------|-----------|-------------|
| Values | Continuous (0 to ∞) | Signal strength (-1 to +1) |
| Baseline | WT simulation | Signal = 0 (no perturbation) |
| Direction | Compare perturbed/baseline ratio | Signal magnitude and sign |
| Mechanism | Production × inhibition | Signal propagation |

Note: RWR doesn't need WT baseline because signals represent deviation from WT.
Signal > 0 means increased vs WT, signal < 0 means decreased vs WT.

For rescue experiments (mutant + exogenous), we simulate:
1. Mutant alone → get signal at phenotype
2. Mutant + exogenous → get signal at phenotype
3. Compare the two signals to classify direction

================================================================================
"""

import json
import subprocess
import sys
from typing import Dict, List, Tuple, Any, Set, Optional
from dataclasses import dataclass
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
from validation_progress import ValidationProgress

# Import shared infrastructure from validation_common
from validation_common import (
    held_out_ids, selection_fit, ungrounded_selection_ids,
    Perturbation,
    TestResult,
    environment_nodes, load_perturbations,
    safe_log2,
    calculate_metrics,
    collect_unknown_modifier_nodes,
    bootstrap_confidence_intervals,
    score_perturbation_complexity,
    measure_path_length,
    export_results_csv,
    export_steady_state_dump,
    format_detailed_result,
    build_validation_report,
    find_perturbations_path,
    split_duplicates, split_conflicts, split_self_baseline,
)


# ============================================================================
# CONFIGURATION - RWR Parameters
# ============================================================================
@dataclass
class RWRConfig:
    """Random Walk with Restart parameters."""
    alpha: float = 0.85            # Restart probability (signal propagation strength)
    threshold: float = 0.00001     # Signal magnitude for direction classification
    max_iterations: int = 50       # Maximum iterations
    convergence_tolerance: float = 0.0001  # When to stop iterating
    direction_threshold: float = 0.00001  # For comparing two simulations (rescue experiments)


# ============================================================================
# DATA STRUCTURES (RWR-specific - different from algebraic/ODE)
# ============================================================================
@dataclass
class Edge:
    """A single edge in the network."""
    source: str
    target: str
    sign: str  # "+" for activation, "-" for inhibition


@dataclass
class Network:
    """Network with edges for signal propagation."""
    metadata: Dict[str, Any]
    nodes: Set[str]
    edges: List[Edge]
    phenotype_node: str


# ============================================================================
# NETWORK LOADER (RWR-specific - loads from network.json, NOT algebraic_equations.json)
# ============================================================================
def load_network(network_path: str) -> Network:
    """
    Load network topology from JSON file.
    Extracts nodes and edges with their signs.
    """
    import light_io  # Light: read short-key/TOON network.json, expand to rich long-key form
    data = light_io.load(network_path)

    nodes = set()
    edges = []
    phenotype_node = None

    # Extract nodes
    nodes_data = data.get('nodes', [])
    for node_data in nodes_data:
        if isinstance(node_data, dict):
            node_id = node_data.get('id', node_data.get('name'))
            nodes.add(node_id)
            if node_data.get('type', node_data.get('node_type')) == 'PHENOTYPE':
                phenotype_node = node_id
        elif isinstance(node_data, str):
            nodes.add(node_data)

    # Extract edges
    edges_data = data.get('edges', [])
    for edge_data in edges_data:
        source = edge_data.get('source', edge_data.get('from'))
        target = edge_data.get('target', edge_data.get('to'))
        sign = edge_data.get('sign', edge_data.get('effect', '+'))

        # Normalize sign
        if sign in ('+', 'activation', 'activates', 'positive', 1, '1'):
            sign = '+'
        else:
            sign = '-'

        edges.append(Edge(source=source, target=target, sign=sign))
        nodes.add(source)
        nodes.add(target)

    return Network(
        metadata=data.get('metadata', {}),
        nodes=nodes,
        edges=edges,
        phenotype_node=phenotype_node
    )


# ============================================================================
# HELPER: Extract edge tuples for path measurement
# ============================================================================
def extract_edges_from_network(network: Network) -> List[Tuple[str, str]]:
    """Extract edges as (source, target) tuples for use with measure_path_length."""
    return [(e.source, e.target) for e in network.edges]


# ============================================================================
# RANDOM WALK SIMULATION ENGINE
# ============================================================================
class RWRSimulator:
    """Random Walk with Restart simulation engine for signed directed graphs."""

    def __init__(self, network: Network, config: RWRConfig):
        self.network = network
        self.config = config

        # Build adjacency structure: target -> [(source, sign), ...]
        self.regulators_of: Dict[str, List[Tuple[str, int]]] = {}
        for node in network.nodes:
            self.regulators_of[node] = []

        for edge in network.edges:
            sign_val = 1 if edge.sign == '+' else -1
            if edge.target in self.regulators_of:
                self.regulators_of[edge.target].append((edge.source, sign_val))

    def modifier_to_initial_signal(self, modifier: float) -> float:
        """
        Convert gene modifier to initial signal value.

        | Modifier | Meaning | Signal |
        |----------|---------|--------|
        | 0.0 | KO | -1.0 |
        | 0.5 | KD | -0.5 |
        | 1.0 | WT | 0.0 |
        | 2.0 | OE | +1.0 |
        """
        if modifier == 0.0:
            return -1.0  # Knockout
        elif modifier == 0.5:
            return -0.5  # Knockdown
        elif modifier >= 2.0:
            return +1.0  # Overexpression
        else:
            # Linear interpolation for other values
            return modifier - 1.0

    def simulate(
        self,
        gene_modifiers: Dict[str, float],
        exogenous_supply: Dict[str, float],
        debug: bool = False
    ) -> Tuple[Dict[str, float], bool, int]:
        """
        Run Random Walk with Restart simulation.

        Signal propagation:
            signal[node] = alpha * mean(sign * signal[regulator]) + (1-alpha) * initial_signal

        Returns:
            signals: Final signal values for all nodes
            converged: Whether simulation converged
            iterations: Number of iterations taken
        """
        # Initialize all signals to 0 (no perturbation = WT)
        signals = {node: 0.0 for node in self.network.nodes}

        # Set initial signals for perturbed genes
        initial_signals: Dict[str, float] = {}

        for gene, modifier in gene_modifiers.items():
            if gene in signals:
                initial_signal = self.modifier_to_initial_signal(modifier)
                initial_signals[gene] = initial_signal
                signals[gene] = initial_signal

        # Set initial signals for exogenous supply (positive impact)
        for node, value in exogenous_supply.items():
            if node in signals:
                # Exogenous supply adds positive signal
                signal_boost = min(value, 1.0)  # Cap at 1.0
                initial_signals[node] = initial_signals.get(node, 0.0) + signal_boost
                signals[node] = initial_signals[node]

        converged = False

        for iteration in range(self.config.max_iterations):
            new_signals = {}
            max_change = 0.0

            for node in self.network.nodes:
                regs = self.regulators_of.get(node, [])

                if len(regs) == 0:
                    # No regulators - keep initial signal or 0
                    new_signals[node] = initial_signals.get(node, 0.0)
                else:
                    # Propagate signal from regulators
                    incoming_sum = sum(
                        sign * signals.get(src, 0.0)
                        for src, sign in regs
                    )
                    incoming_mean = incoming_sum / len(regs)

                    # Damped update with restart
                    initial = initial_signals.get(node, 0.0)
                    new_signals[node] = self.config.alpha * incoming_mean + (1 - self.config.alpha) * initial

                change = abs(new_signals[node] - signals[node])
                max_change = max(max_change, change)

            signals = new_signals

            if debug and iteration < 10:
                phenotype = self.network.phenotype_node
                print(f"  Iter {iteration+1}: phenotype_signal={signals.get(phenotype, 0):.6f}, max_change={max_change:.6f}")

            if max_change < self.config.convergence_tolerance:
                converged = True
                return signals, converged, iteration + 1

        return signals, converged, self.config.max_iterations

    def classify_direction_from_signal(self, signal: float) -> str:
        """
        Classify direction based on signal magnitude.

        signal > threshold: "increased" (positive deviation from WT)
        signal < -threshold: "decreased" (negative deviation from WT)
        otherwise: "unchanged"
        """
        if signal > self.config.threshold:
            return 'increased'
        elif signal < -self.config.threshold:
            return 'decreased'
        else:
            return 'unchanged'

    def classify_direction_comparative(self, baseline: float, perturbed: float) -> str:
        """
        Classify direction by comparing two signal values (for rescue experiments).

        Used when comparing mutant+treatment vs mutant alone.
        """
        diff = perturbed - baseline

        if diff > self.config.threshold:
            return 'increased'
        elif diff < -self.config.threshold:
            return 'decreased'
        else:
            return 'unchanged'


# ============================================================================
# VALIDATION ENGINE
# ============================================================================
class Validator:
    """Validates network against perturbation tests using RWR simulation."""

    def __init__(self, simulator: RWRSimulator, config: RWRConfig,
                 algebraic_nodes: Set[str] = None, capture_full_state: bool = False):
        self.simulator = simulator
        self.config = config
        # For fair comparison with Flash-P/ODE, also check against algebraic equations nodes
        self.algebraic_nodes = algebraic_nodes
        self.capture_full_state = capture_full_state
        # Pre-extract edges for path measurement
        self.edge_tuples = extract_edges_from_network(simulator.network)

    def run_perturbation(self, pert: Perturbation) -> TestResult:
        """Run a single perturbation test and return the result as TestResult."""
        phenotype = pert.phenotype_node or self.simulator.network.phenotype_node

        # Determine gene_modifier for reporting (primary modifier value)
        if pert.gene_modifiers:
            gene_modifier = list(pert.gene_modifiers.values())[0]
        else:
            gene_modifier = 1.0

        if pert.comparison_baseline == 'WT' or pert.comparison_baseline == 'wt':
            # Standard comparison: perturbed vs WT
            # WT signal is 0, so we just look at the perturbed signal
            signals, converged, iterations = self.simulator.simulate(
                pert.gene_modifiers,
                pert.exogenous_supply
            )
            signal_value = signals.get(phenotype, 0.0)
            baseline_signal = 0.0  # WT baseline
            baseline_signals = {node:0.0 for node in self.simulator.network.nodes} if self.capture_full_state else {}

            # Classify based on signal magnitude
            predicted = self.simulator.classify_direction_from_signal(signal_value)

            # Map signal to pseudo-ratio for consistent output format
            # signal > 0 means increased, so ratio = 1.0 + signal gives correct direction
            pseudo_ratio = 1.0 + signal_value

            # Capture full state if requested
            steady_state_perturbed = dict(signals) if self.capture_full_state else None

        elif (pert.comparison_baseline == 'condition'
              or (pert.comparison_baseline == 'epistasis' and pert.baseline_modifiers)):
            # Epistasis: compare compound perturbation vs simpler perturbation
            # First, simulate the simpler perturbation (baseline)
            baseline_signals, _, _ = self.simulator.simulate(
                pert.baseline_modifiers,
                pert.baseline_exogenous
            )
            baseline_signal = baseline_signals.get(phenotype, 0.0)

            # Then, simulate the full compound perturbation
            perturbed_signals, converged, iterations = self.simulator.simulate(
                pert.gene_modifiers,
                pert.exogenous_supply
            )
            signal_value = perturbed_signals.get(phenotype, 0.0)

            # Classify based on comparative difference
            predicted = self.simulator.classify_direction_comparative(baseline_signal, signal_value)

            # Diff-based pseudo-ratio
            diff = signal_value - baseline_signal
            pseudo_ratio = 1.0 + diff

            # Capture full state if requested
            steady_state_perturbed = dict(perturbed_signals) if self.capture_full_state else None

        else:
            # Rescue experiment: compare mutant+treatment vs mutant alone
            # First, simulate mutant alone
            baseline_signals, _, _ = self.simulator.simulate(
                pert.gene_modifiers,
                pert.baseline_exogenous  # none, or the shared condition (be)
            )
            baseline_signal = baseline_signals.get(phenotype, 0.0)

            # Then, simulate mutant + treatment
            perturbed_signals, converged, iterations = self.simulator.simulate(
                pert.gene_modifiers,
                pert.exogenous_supply
            )
            signal_value = perturbed_signals.get(phenotype, 0.0)

            # Classify based on comparative difference
            predicted = self.simulator.classify_direction_comparative(baseline_signal, signal_value)

            # Diff-based pseudo-ratio
            diff = signal_value - baseline_signal
            pseudo_ratio = 1.0 + diff

            # Capture full state if requested
            steady_state_perturbed = dict(perturbed_signals) if self.capture_full_state else None

        # Compute log2 fold change from pseudo-ratio
        log2fc = safe_log2(pseudo_ratio) if pseudo_ratio > 0 else float('-inf')

        # Compute complexity and path length
        complexity_score, complexity_label = score_perturbation_complexity(pert)

        network_nodes = self.simulator.network.nodes
        perturbed_nodes = [g for g in pert.gene_modifiers.keys() if g in network_nodes]
        if not perturbed_nodes:
            perturbed_nodes = [n for n in pert.exogenous_supply.keys() if n in network_nodes]
        path_length, path = measure_path_length(self.edge_tuples, perturbed_nodes, phenotype)

        # Extract exogenous supply info for reporting
        exo_node = ""
        exo_value = 0.0
        if pert.exogenous_supply:
            exo_node = ", ".join(pert.exogenous_supply.keys())
            exo_value = list(pert.exogenous_supply.values())[0]

        return TestResult(
            test_id=pert.test_id,
            gene=pert.gene,
            perturbation_type=pert.perturbation_type,
            gene_modifier=gene_modifier,
            exogenous_node=exo_node,
            exogenous_value=exo_value,
            wt_value=0.0,  # WT signal is always 0 in RWR
            perturbed_value=signal_value,
            comparison_baseline=pert.comparison_baseline,
            comparison_baseline_value=baseline_signal,
            ratio=round(pseudo_ratio, 6),
            log2_fold_change=round(log2fc, 4) if log2fc != float('-inf') else float('-inf'),
            direction_threshold=self.config.threshold,
            predicted_direction=predicted,
            expected_direction=pert.expected_direction,
            correct=(predicted == pert.expected_direction),
            phenotype_node=phenotype,
            converged=converged,
            iterations=iterations,
            complexity_score=complexity_score,
            complexity_label=complexity_label,
            path_length=path_length,
            path=path,
            evidence_sentence=pert.evidence_sentence,
            evidence_doi=pert.evidence_doi,
            steady_state_wt=None,  # RWR WT is implicitly all zeros
            steady_state_perturbed=steady_state_perturbed,
            steady_state_reference=dict(baseline_signals) if self.capture_full_state else None,
        )

    def validate_all(self, perturbations: List[Perturbation], progress=None) -> Tuple[List[TestResult], List[Perturbation]]:
        """Run all perturbation tests, returning results and skipped tests."""
        results = []
        skipped = []

        for pert in perturbations:
            if not pert.in_network:
                skipped.append(pert)
                continue

            if not pert.gene_modifiers and not pert.exogenous_supply:
                skipped.append(pert)
                continue

            # Check if perturbed genes are in the network
            # For fair comparison, check against algebraic_nodes if available
            nodes_to_check = self.algebraic_nodes if self.algebraic_nodes else self.simulator.network.nodes
            genes_in_network = False
            for gene in pert.gene_modifiers:
                if gene in nodes_to_check:
                    genes_in_network = True
                    break
            for node in pert.exogenous_supply:
                if node in nodes_to_check:
                    genes_in_network = True
                    break

            if not genes_in_network:
                skipped.append(pert)
                continue

            result = self.run_perturbation(pert)
            results.append(result)
            if progress is not None:
                progress(result, pert)

        return results, skipped


# ============================================================================
# MAIN VALIDATION FUNCTION
# ============================================================================
def _input_paths(network_dir: str, paths: Optional[best_model.ModelPaths]):
    """(network, algebraic equations, tests, error) for the baseline or one
    iteration; error names the missing file (None when the inputs exist).
    The equations file is optional, as before (it only fixes the node set)."""
    base_path = Path(network_dir)
    if paths is None:
        paths = best_model.baseline_paths(base_path)
    if not paths.network.exists():
        return None, None, None, f"Network file not found: {paths.network}"
    if paths.iteration is None:
        perturbations_path = find_perturbations_path(str(base_path))
        if perturbations_path is None:
            return None, None, None, f"Perturbations file not found in {base_path / 'data'}"
    else:
        perturbations_path = paths.tests
        if not perturbations_path.exists():
            return None, None, None, f"Tests snapshot not found: {perturbations_path}"
    return paths.network, paths.equations, perturbations_path, None


def validate_network(network_dir: str, alpha: float = 0.85, threshold: float = 0.01,
                     export_csv: bool = False, full_state: bool = False,
                     *, paths: Optional[best_model.ModelPaths] = None) -> Dict[str, Any]:
    """
    Validate a single network directory using RWR simulation.

    Args:
        network_dir: Path to network directory
        alpha: Restart probability (default 0.85)
        threshold: Signal threshold for direction classification (default 0.01)
        export_csv: If True, export results to CSV
        full_state: If True, capture full node signals for each test
        paths: None = the baseline (network/, data/, validation/), as before;
               best_model.iteration_paths(net, N) = refinement/iteration_N/
               (snapshots read there, CSV / steady-state outputs written there)

    Returns:
        Validation report dictionary
    """
    base_path = Path(network_dir)
    if paths is None:
        paths = best_model.baseline_paths(base_path)

    network_path, algebraic_path, perturbations_path, error = _input_paths(network_dir, paths)
    if error:
        return {"error": error}

    print(f"\n{'='*70}")
    print(f"RWR VALIDATION: {base_path.name}")
    print(f"{'='*70}")
    print(f"Model: {paths.label}")

    # Load network
    print(f"Loading network from: {network_path}")
    network = load_network(str(network_path))
    print(f"  Loaded {len(network.nodes)} nodes, {len(network.edges)} edges")
    print(f"  Phenotype node: {network.phenotype_node}")

    # Load algebraic equations to get consistent node set for fair comparison
    algebraic_nodes = None
    if algebraic_path.exists():
        import light_io  # Light: expand short-key equations so eq['node'] resolves
        alg_data = light_io.load(str(algebraic_path))
        equations = alg_data.get('equations', [])
        # Equations can be a list of dicts with 'node' keys, or a dict keyed by node
        if isinstance(equations, list):
            algebraic_nodes = set(eq.get('node') for eq in equations if isinstance(eq, dict))
        else:
            algebraic_nodes = set(equations.keys())
            print(f"  Algebraic equations: {len(algebraic_nodes)} nodes (for fair comparison)")

    # Load perturbations using shared loader
    print(f"Loading perturbations from: {perturbations_path}")
    all_perturbations = load_perturbations(str(perturbations_path),
                                           environment_nodes(str(network_path)))
    print(f"  Loaded {len(all_perturbations)} perturbation tests")
    # A duplicate encoding (flag duplicate_of:) is the same experiment again: score it once
    perturbations, duplicate_ids = split_duplicates(all_perturbations)
    # Tests that share a simulation but not an expected direction: no model fits the set
    perturbations, conflict_sets = split_conflicts(perturbations)
    # A test whose baseline is its own perturbed state is "no change" under any network
    perturbations, self_baseline_ids = split_self_baseline(perturbations)
    if duplicate_ids:
        print(f"  Duplicate encodings not scored ({len(duplicate_ids)}): {', '.join(duplicate_ids)}")
    if conflict_sets:
        print(f"  Conflicting tests not scored (same simulation, different observed direction; "
              f"{len(conflict_sets)} sets): " + "; ".join(", ".join(c["tests"]) for c in conflict_sets))
    if self_baseline_ids:
        print(f"  Tests compared with themselves not scored (re-encode them; {len(self_baseline_ids)}): "
              f"{', '.join(self_baseline_ids)}")

    # Create simulator and validator
    config = RWRConfig(alpha=alpha, threshold=threshold)

    print(f"\nRWR parameters:")
    print(f"  alpha (restart probability): {config.alpha}")
    print(f"  threshold (direction): {config.threshold}")
    print(f"  max_iterations: {config.max_iterations}")
    print(f"  convergence_tolerance: {config.convergence_tolerance}")

    simulator = RWRSimulator(network, config)
    validator = Validator(simulator, config, algebraic_nodes=algebraic_nodes,
                          capture_full_state=full_state)

    # Run validation
    print(f"\nRunning RWR validation...")
    progress = ValidationProgress(paths.results_dir, "RWR")
    progress.begin("simulation", len(perturbations), parameters={"alpha":alpha})
    results, skipped = validator.validate_all(perturbations, progress=progress.result)

    print(f"  Tested: {len(results)}")
    print(f"  Skipped (not in network): {len(skipped)}")

    if len(results) == 0:
        return {
            "error": "No perturbation tests could be executed",
            "network": base_path.name,
            "skipped": len(skipped)
        }

    # I4: report which tests were skipped and which scored tests still perturb a
    # node absent from the network — mirrors flashp_validator / ode_validator.
    skipped_ids = [p.test_id for p in skipped]
    unknown_nodes = collect_unknown_modifier_nodes(perturbations, results, network.nodes)

    # Calculate metrics using shared function (includes FRS when counts provided)
    n_nodes = len(network.nodes)
    n_edges = len(network.edges)
    # RWR's ratio is a pseudo-ratio (1 + signal): re-scoring it at 0.05 is
    # meaningless, so no reference-threshold fit for this method.
    metrics = calculate_metrics(results, n_nodes=n_nodes, n_edges=n_edges,
                                skipped_tests=skipped_ids,
                                unknown_modifier_nodes=unknown_nodes,
                                reference_threshold=None,
                                duplicate_tests=duplicate_ids,
                                conflicting_tests=conflict_sets, self_baseline_tests=self_baseline_ids)

    # Bootstrap confidence intervals
    ci = bootstrap_confidence_intervals(results)

    # Print results
    print(f"\n{'='*50}")
    print("RWR RESULTS SUMMARY")
    print(f"{'='*50}")
    print(f"Fit, phenotype changed: {metrics['changed_fit']}% ({metrics['changed_correct']}/{metrics['changed_total']})")
    print(f"Fit, phenotype unchanged: {metrics['unchanged_fit']}% ({metrics['unchanged_correct']}/{metrics['unchanged_total']})")
    print(f"Fit, all tests: {metrics['overall_accuracy']}% ({metrics['correct']}/{metrics['total']})")
    print(f"Cohen's Kappa: {metrics['cohens_kappa']}")
    print(f"MCC: {metrics['mcc']}")
    print(f"Convergence Rate: {metrics['convergence_rate']}%")

    if ci:
        print(f"95% CI (fit): {ci['accuracy_ci']}")

    print(f"\nPer-class metrics:")
    for label, m in metrics['per_class'].items():
        print(f"  {label}: P={m['precision']:.3f} R={m['recall']:.3f} F1={m['f1']:.3f} (n={m['support']})")

    # Show failures
    failures = [r for r in results if not r.correct]
    if failures:
        print(f"\n{'='*50}")
        print(f"FAILURES ({len(failures)} tests)")
        print(f"{'='*50}")
        for f in failures[:15]:
            print(f"  {f.test_id}: expected={f.expected_direction}, predicted={f.predicted_direction}, signal={f.perturbed_value:.4f}")
        if len(failures) > 15:
            print(f"  ... and {len(failures) - 15} more failures")

    # Export CSV if requested (validation/, or the iteration's own folder)
    if export_csv:
        csv_path = paths.results_dir / 'rwr_validation_results.csv'
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        export_results_csv(results, str(csv_path))
        print(f"\nCSV exported to: {csv_path}")

    # Export full state dump if requested
    if full_state:
        dump_path = paths.results_dir / 'rwr_steady_state_dump.json'
        dump_path.parent.mkdir(parents=True, exist_ok=True)
        export_steady_state_dump(results, str(dump_path))
        print(f"Steady-state dump saved to: {dump_path}")

    # Build v1.0 schema-compliant report
    report = build_validation_report(
        network_name=base_path.name,
        phenotype=network.metadata.get('phenotype', 'unknown'),
        species=network.metadata.get('species', 'unknown'),
        method='Random Walk with Restart (RWR)',
        parameters={
            'alpha': config.alpha,
            'threshold': config.threshold,
            'max_iterations': config.max_iterations,
            'convergence_tolerance': config.convergence_tolerance,
            'direction_threshold': config.direction_threshold,
        },
        results=results,
        total_perturbations=len(all_perturbations),
        skipped=len(skipped),
        skipped_tests=skipped_ids,
        duplicate_tests=duplicate_ids,
        conflicting_tests=conflict_sets, self_baseline_tests=self_baseline_ids,
        unknown_modifier_nodes=unknown_nodes,
        n_nodes=n_nodes,
        n_edges=n_edges,
        best_alpha=config.alpha,
        reference_threshold=None,
    )

    return report


def run_sensitivity_analysis(network_dir: str, export_csv: bool = False,
                             full_state: bool = False,
                             *, paths: Optional[best_model.ModelPaths] = None) -> Dict[str, Any]:
    """
    Run sensitivity analysis for RWR alpha parameter.
    Threshold is fixed at 0.00001.

    Sweeps:
    - alpha: [0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.99]

    Returns best parameters and full results.
    """
    base_path = Path(network_dir)

    # Parameter range for alpha (threshold is fixed)
    alpha_values = [0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.99]
    fixed_threshold = 0.00001

    print(f"\n{'='*70}")
    print(f"RWR SENSITIVITY ANALYSIS: {base_path.name}")
    print(f"{'='*70}")
    print(f"Sweeping alpha: {alpha_values}")
    print(f"Fixed threshold: {fixed_threshold}")

    results_list = []
    best_accuracy = -1
    best_alpha = 0.85
    best_report = None
    held = held_out_ids(base_path)
    selected_paths = paths or best_model.baseline_paths(base_path)
    excluded = ungrounded_selection_ids(base_path, selected_paths.tests)
    progress = ValidationProgress(selected_paths.results_dir, "RWR")
    progress.begin("sweep", len(alpha_values))


    for alpha in alpha_values:
        # Run validation silently
        report = validate_network_silent(str(network_dir), alpha=alpha, threshold=fixed_threshold,
                                         paths=paths)

        if 'error' in report:
            progress.sweep({'alpha':alpha}, None, valid=False)
            continue

        accuracy = report['metrics']['overall_accuracy']
        selection = selection_fit(report, held, excluded)
        progress.sweep({'alpha':alpha}, round(selection,1))
        kappa = report['metrics']['cohens_kappa']
        mcc = report['metrics']['mcc']

        results_list.append({
            'alpha': alpha,
            'accuracy': accuracy,
            'selection_fit': round(selection, 1),
            'kappa': kappa,
            'mcc': mcc
        })

        if selection > best_accuracy:
            best_accuracy = selection
            best_alpha = alpha
            best_report = report

    # Print results
    print(f"\n{'='*50}")
    print("SENSITIVITY RESULTS")
    print(f"{'='*50}")
    print(f"{'Alpha':>8} {'Fit':>10} {'Kappa':>10} {'MCC':>10}")
    print("-" * 40)
    for r in results_list:
        marker = " *" if r['alpha'] == best_alpha else ""
        print(f"{r['alpha']:>8.2f} {r['accuracy']:>9.1f}% {r['kappa']:>10.4f} {r['mcc']:>10.4f}{marker}")

    print(f"\nBest alpha: {best_alpha}")
    print(f"Best fit on the shown tests whose phenotype changed (held-back fifth excluded): {best_accuracy:.1f}%")

    # Re-run the best alpha through the full report builder: the silent sweep report lacks
    # the metadata validate_schema.py requires; csv/full-state output is written when requested.
    if best_report is not None:
        best_report = validate_network(str(network_dir), alpha=best_alpha,
                                       threshold=fixed_threshold,
                                       export_csv=export_csv, full_state=full_state,
                                       paths=paths)

    # Build sensitivity report
    sensitivity_report = {
        'network': base_path.name,
        'method': 'Random Walk with Restart - Sensitivity Analysis',
        'parameter_ranges': {
            'alpha': alpha_values,
            'threshold': fixed_threshold
        },
        'results': results_list,
        'best_alpha': best_alpha,
        'best_accuracy': best_model.fit_of(best_report) if best_model.fit_of(best_report) is not None else best_accuracy,
        'selected_on': 'visible grounded tests (held-back and ungrounded excluded)',
        'selection_excluded_ungrounded': len(excluded),
        'best_report': best_report
    }

    return sensitivity_report


def validate_network_silent(network_dir: str, alpha: float = 0.85,
                            threshold: float = 0.00001,
                            *, paths: Optional[best_model.ModelPaths] = None) -> Dict[str, Any]:
    """Run validation without printing (for sensitivity analysis)."""
    base_path = Path(network_dir)

    network_path, algebraic_path, perturbations_path, error = _input_paths(network_dir, paths)
    if error:
        return {"error": error}

    network = load_network(str(network_path))
    perturbations, duplicate_ids = split_duplicates(load_perturbations(
        str(perturbations_path), environment_nodes(str(network_path))))
    # Tests that share a simulation but not an expected direction: no model fits the set
    perturbations, conflict_sets = split_conflicts(perturbations)
    # A test whose baseline is its own perturbed state is "no change" under any network
    perturbations, self_baseline_ids = split_self_baseline(perturbations)

    # Load algebraic equations for fair comparison node set
    algebraic_nodes = None
    if algebraic_path.exists():
        import light_io  # Light: expand short-key equations so eq['node'] resolves
        alg_data = light_io.load(str(algebraic_path))
        equations = alg_data.get('equations', [])
        if isinstance(equations, list):
            algebraic_nodes = set(eq.get('node') for eq in equations if isinstance(eq, dict))
        else:
            algebraic_nodes = set(equations.keys())

    config = RWRConfig(alpha=alpha, threshold=threshold)
    simulator = RWRSimulator(network, config)
    validator = Validator(simulator, config, algebraic_nodes=algebraic_nodes)

    results, skipped = validator.validate_all(perturbations)

    if len(results) == 0:
        return {"error": "No perturbation tests could be executed"}

    metrics = calculate_metrics(
        results, n_nodes=len(network.nodes), n_edges=len(network.edges),
        skipped_tests=[p.test_id for p in skipped],
        unknown_modifier_nodes=collect_unknown_modifier_nodes(
            perturbations, results, network.nodes),
        reference_threshold=None,
        duplicate_tests=duplicate_ids,
        conflicting_tests=conflict_sets, self_baseline_tests=self_baseline_ids,
    )
    ci = bootstrap_confidence_intervals(results)
    failures = [r for r in results if not r.correct]

    return {
        'network': base_path.name,
        'parameters': {'alpha': alpha, 'threshold': threshold},
        'metrics': metrics,
        'confidence_intervals': ci,
        'tested': len(results),
        'skipped': len(skipped),
        'failures': [
            format_detailed_result(f) for f in failures
        ],
        'detailed_results': [
            format_detailed_result(r) for r in results
        ]
    }


# <pipeline root>/networks — this file lives in <pipeline root>/Agent/shared/
DEFAULT_NETWORKS_DIR = Path(__file__).resolve().parent.parent.parent / 'networks'


def main():
    """Main entry point."""
    if len(sys.argv) < 2:
        print(__doc__)
        print("\nUsage: python rwr_validator.py <network_dir> [--alpha value]")
        print("       python rwr_validator.py <network_dir> --sensitivity")
        print("       python rwr_validator.py <network_dir> --csv --full-state")
        print("       python rwr_validator.py <network_dir> --iteration N [--sensitivity]")
        print("       python rwr_validator.py --all [--sensitivity]")
        print("\nNote: threshold is fixed at 0.00001")
        sys.exit(1)

    # Parse optional parameters
    alpha = 0.85
    threshold = 0.00001  # Fixed, not configurable
    sensitivity = False
    export_csv = False
    full_state = False
    iteration = None
    args = sys.argv[1:]
    filtered_args = []

    i = 0
    while i < len(args):
        if args[i] == '--iteration':
            value = args[i + 1] if i + 1 < len(args) else ''
            if not value.isdigit():
                print("Error: --iteration needs a whole number N (refinement/iteration_N/).",
                      file=sys.stderr)
                sys.exit(2)
            iteration = int(value)
            i += 2
        elif args[i] == '--alpha' and i + 1 < len(args):
            alpha = float(args[i + 1])
            i += 2
        elif args[i] == '--threshold' and i + 1 < len(args):
            # Accept but ignore - threshold is fixed
            print("Warning: --threshold is ignored. Threshold is fixed at 0.00001")
            i += 2
        elif args[i] == '--sensitivity':
            sensitivity = True
            i += 1
        elif args[i] == '--csv':
            export_csv = True
            i += 1
        elif args[i] == '--full-state':
            full_state = True
            i += 1
        else:
            filtered_args.append(args[i])
            i += 1

    if iteration is not None and (len(filtered_args) != 1 or filtered_args[0] == '--all'):
        print("Error: --iteration takes exactly one <network_dir> and cannot be "
              "combined with --all.", file=sys.stderr)
        sys.exit(2)

    if filtered_args[0] == '--all':
        # Scan a networks directory: `--all <dir>`, default DEFAULT_NETWORKS_DIR
        # (script-relative <pipeline root>/networks, ruling R8 — not cwd-relative).
        base = Path(filtered_args[1]).resolve() if len(filtered_args) > 1 else DEFAULT_NETWORKS_DIR
        network_dirs = sorted(
            d for d in base.iterdir()
            if d.is_dir() and (d / 'network' / 'network.json').exists()
        ) if base.is_dir() else []
    else:
        network_dirs = [Path(d).resolve() for d in filtered_args]

    all_reports = []
    failures = 0

    for network_dir in network_dirs:
        if not network_dir.exists():
            print(f"Error: Directory not found: {network_dir}")
            failures += 1
            continue

        # Where this run reads and writes: the baseline, or refinement/iteration_N/
        paths = (best_model.iteration_paths(network_dir, iteration)
                 if iteration is not None else None)
        out_dir = paths.results_dir if paths else network_dir / 'validation'

        if sensitivity:
            # Run sensitivity analysis
            report = run_sensitivity_analysis(str(network_dir),
                                              export_csv=export_csv,
                                              full_state=full_state,
                                              paths=paths)
            all_reports.append(report)

            if 'error' in report or not report.get('best_report'):
                print(f"Error: {report.get('error', 'sensitivity run produced no best report')} — results not written")
                failures += 1
                continue

            # Save sensitivity report
            output_path = out_dir / 'rwr_sensitivity_results.json'
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                # Light: drop embedded best_report (duplicates rwr_validation_results.json)
                json.dump({k: v for k, v in report.items() if k != 'best_report'}, f, indent=2)
            print(f"\nSensitivity report saved to: {output_path}")

            # Also save best result as main validation
            if report.get('best_report'):
                best_output = out_dir / 'rwr_validation_results.json'
                with open(best_output, 'w', encoding='utf-8') as f:
                    json.dump(report['best_report'], f, indent=2)
        else:
            report = validate_network(str(network_dir), alpha=alpha, threshold=threshold,
                                      export_csv=export_csv, full_state=full_state,
                                      paths=paths)
            all_reports.append(report)

            # Save individual report
            output_path = out_dir / 'rwr_validation_results.json'
            if 'error' in report:
                # Never replace existing valid results with an error payload.
                print(f"Error: {report['error']} — results not written")
                failures += 1
                continue
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(report, f, indent=2)
            print(f"\nRWR report saved to: {output_path}")

    # Print comparison summary
    if len(all_reports) > 1:
        print(f"\n{'='*70}")
        if sensitivity:
            print("RWR SENSITIVITY ANALYSIS SUMMARY")
            print(f"{'='*70}")
            print(f"{'Network':<45} {'Best Alpha':>12} {'Fit':>10}")
            print("-" * 70)
            for r in all_reports:
                if 'error' not in r and 'best_alpha' in r:
                    print(f"{r['network']:<45} {r['best_alpha']:>12.2f} {r['best_accuracy']:>9.1f}%")
        else:
            print("RWR CROSS-NETWORK COMPARISON")
            print(f"{'='*70}")
            print(f"{'Network':<45} {'Fit':>10} {'Kappa':>10} {'MCC':>10}")
            print("-" * 75)
            for r in all_reports:
                if 'error' not in r:
                    print(f"{r['network']:<45} {r['metrics']['overall_accuracy']:>9.1f}% {r['metrics']['cohens_kappa']:>10.4f} {r['metrics']['mcc']:>10.4f}")

    if failures or not network_dirs:
        sys.exit(1)

    return all_reports


if __name__ == '__main__':
    main()
