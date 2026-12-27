#!/usr/bin/env python3
"""
================================================================================
ODE VALIDATOR - Normalized Hill Function Simulation
================================================================================

Validates network accuracy by simulating perturbations using ODE dynamics with
normalized Hill functions. This is a PLUGIN validator that can be used alongside
the main flashp_validator.py (algebraic rules).

USAGE:
    python ode_validator.py <network_dir>
    python ode_validator.py <network_dir> --K 0.5 --n 3
    python ode_validator.py <network_dir> --csv
    python ode_validator.py <network_dir> --full-state
    python ode_validator.py <network_dir> --iteration N [--sensitivity]
    python ode_validator.py --all
    python ode_validator.py --all --sensitivity --csv --full-state

EXAMPLES:
    python ode_validator.py flowering_time_arabidopsis_network
    python ode_validator.py shoot_branching_rice_network --K 2.0 --n 2
    python ode_validator.py --all

INPUT FILES REQUIRED:
    <network_dir>/network/algebraic_equations.json
    <network_dir>/data/reconciled_perturbation_dataset.json

OUTPUT FILES CREATED:
    <network_dir>/validation/ode_validation_results.json
    <network_dir>/validation/ode_sensitivity_results.json  (with --sensitivity)
    <network_dir>/validation/ode_validation_results.csv    (with --csv)
    <network_dir>/validation/ode_steady_state_dump.json    (with --full-state)
    <network_dir>/network/ode_equations.json               (Hill formula docs)

--iteration N reads refinement/iteration_N/equations_snapshot.json and the
iteration's tests snapshot and writes every output above into
refinement/iteration_N/ (ode_equations.json included). It takes exactly one
<network_dir>; with --all, or a missing N, it exits 2.

================================================================================
REPORTED PROPAGATION (branch trim3-ode-variants): LOG-LINEAR RESPONSE
================================================================================

The reported model is the log-linear response of the Hill model below (PROPAGATION,
LogLinearSimulator): around wild type, every edge passes a fixed share of a fold change,

    ln x_node = a * sum(ln x_activators) - b * sum(ln x_inhibitors)
                + ln(gene_modifier) + ln(1 + exogenous_supply)
    a = n K^n / (K^n + 1)        b = n / (K^n + 1)

solved exactly as a linear system. The changes of a multi-part test add up, so no part masks
another; a knockout is simulated at 0.01 (ln 0.01) and no longer responds to its regulators
(ko_clamp), so a change that reaches the trait only through a knocked-out node has no effect.
K and n are swept as before. The Hill ODE below stays available (ODEConfig(model="hill")) for
comparison; ODEConfig(ko_clamp=False) is the log-linear model without the clamp.

================================================================================
HILL FUNCTION FORMULAS (Normalized so f(1) = 1)
================================================================================

Activation (normalized Hill):
    f(x) = x^n * (K^n + 1) / (K^n + x^n)
    Satisfies: f(1) = 1.0

Inhibition (normalized Hill):
    g(x) = (K^n + 1) / (K^n + x^n)
    Satisfies: g(1) = 1.0

ODE dynamics:
    dx/dt = production - decay
    production = product(activation) * product(inhibition) * modifier + exogenous
    decay = x (linear decay with rate 1)

At steady state: x = production (when decay rate = 1)

Default Parameters:
- K = 1.0               (Hill constant - higher = more switch-like)
- n = 2                 (Hill coefficient - cooperativity)
- dt = 0.1              (Euler integration step)
- max_time = 50         (Maximum simulation time)
- convergence_tol = 0.0001  (Steady-state criterion)
- direction_threshold = 0.01  (+-1% for increased/decreased/unchanged;
                                validation_common.DIRECTION_THRESHOLD, Decision D8)

================================================================================
COMPARISON RULES (Same as algebraic method)
================================================================================

| Perturbation Type      | Compare To      | Example              |
|------------------------|-----------------|----------------------|
| Mutant + Exogenous     | Mutant alone    | max1+SL vs max1      |
| All other perturbations| Wild-type (WT)  | max1 vs WT           |

================================================================================
"""

import json
import subprocess
import sys
from typing import Dict, List, Tuple, Any, Optional
from dataclasses import dataclass
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
from validation_progress import ValidationProgress
import loop_gain

from validation_common import (
    Equation,
    AlgebraicNetwork,
    Perturbation,
    TestResult,
    load_equations,
    environment_nodes, load_perturbations,
    find_equations_path,
    find_perturbations_path,
    classify_direction,
    held_out_ids, selection_fit, ungrounded_selection_ids,
    safe_log2,
    calculate_metrics,
    bootstrap_confidence_intervals,
    score_perturbation_complexity,
    measure_path_length,
    export_results_csv,
    export_steady_state_dump,
    format_detailed_result,
    build_validation_report,
    DIRECTION_THRESHOLD,
    collect_unknown_modifier_nodes,
    split_duplicates, split_conflicts, split_self_baseline,
)


# ============================================================================
# CONFIGURATION - ODE Parameters
# ============================================================================
@dataclass
class ODEConfig:
    """ODE simulation parameters."""
    K: float = 1.0                 # Hill constant
    n: int = 2                     # Hill coefficient (cooperativity)
    dt: float = 0.1                # Euler integration step
    max_time: float = 50.0         # Maximum simulation time
    convergence_tolerance: float = 0.0001  # Steady-state criterion
    direction_threshold: float = DIRECTION_THRESHOLD  # +-1% (shared, D8)
    activator_floor: float = 0.01  # Basal expression when activators zero
    # Propagation variants (trim3-ode-variants; the defaults are the v1.0 model):
    # model    "hill" = the ODE below; "loglinear" = its first-order response in log space
    #          (LogLinearSimulator): changes add up, nothing masks or saturates
    # combine  "and" = activators multiply, so each one is essential; "mean" = their average,
    #          so losing one of several activators removes only its share
    # ko_level the value a knockout (gene modifier 0) is simulated at; above 0 = leaky knockout
    # ko_clamp (log-linear only) a knocked-out node no longer responds to its regulators, so a
    #          change acting only through it has no effect (epistasis, insensitivity); on in v1.1,
    #          chosen by the no-change screen (analysis/propagation/screen_clamp.py)
    model: str = "loglinear"       # PROPAGATION: the reported model on this branch
    combine: str = "and"
    ko_level: float = 0.0
    ko_clamp: bool = True


PROPAGATION = ODEConfig.model    # "loglinear": the reported propagation


def method_label(config: "ODEConfig") -> str:
    return "ODE (log-linear response)" if config.model == "loglinear" else "ODE (Hill Functions)"


def formulas(config: "ODEConfig") -> Dict[str, str]:
    """The propagation rule as text, for the reports (key names kept from the Hill version)."""
    K, n = config.K, config.n
    if config.model == "loglinear":
        return {
            "activation_formula": f"each activator adds a * ln(activator), a = {n}*{K}^{n}/({K}^{n}+1)",
            "inhibition_formula": f"each inhibitor adds -b * ln(inhibitor), b = {n}/({K}^{n}+1)",
        }
    return {
        "activation_formula": f"f(x) = x^{n} * ({K}^{n} + 1) / ({K}^{n} + x^{n})",
        "inhibition_formula": f"g(x) = ({K}^{n} + 1) / ({K}^{n} + x^{n})",
    }


# ============================================================================
# HILL FUNCTIONS (Normalized so f(1) = 1)
# ============================================================================
def hill_activation(x: float, K: float = 1.0, n: int = 2) -> float:
    """
    Normalized Hill activation function.
    f(x) = x^n * (K^n + 1) / (K^n + x^n)

    Properties:
    - f(0) = 0
    - f(1) = 1 (normalized)
    - f(inf) = (K^n + 1) -> increases for x >> K
    - Sigmoidal shape controlled by n (cooperativity)
    """
    if x <= 0:
        return 0.0
    K_n = K ** n
    x_n = x ** n
    return x_n * (K_n + 1) / (K_n + x_n)


def hill_inhibition(x: float, K: float = 1.0, n: int = 2) -> float:
    """
    Normalized Hill inhibition function.
    g(x) = (K^n + 1) / (K^n + x^n)

    Properties:
    - g(0) = (K^n + 1) / K^n = 1 + 1/K^n -> de-repression
    - g(1) = 1 (normalized)
    - g(inf) -> 0 (full inhibition)
    - Sigmoidal shape controlled by n
    """
    if x <= 0:
        # When inhibitor is 0, use de-repression
        K_n = K ** n
        return (K_n + 1) / K_n
    K_n = K ** n
    x_n = x ** n
    return (K_n + 1) / (K_n + x_n)


# ============================================================================
# ODE SIMULATION ENGINE
# ============================================================================
class ODESimulator:
    """ODE simulation engine using normalized Hill functions."""

    def __init__(self, network: AlgebraicNetwork, config: ODEConfig):
        self.network = network
        self.config = config
        # Identify source nodes (no activators, no inhibitors) -- their value
        # is fully determined by gene_modifier/exogenous with no dynamics
        self.source_nodes = set()
        for node, eq in network.equations.items():
            if not eq.activators and not eq.inhibitors:
                self.source_nodes.add(node)

    def compute_production(
        self,
        eq: Equation,
        node_values: Dict[str, float],
        gene_modifiers: Dict[str, float],
        exogenous_supply: Dict[str, float]
    ) -> float:
        """
        Compute production rate for a node.
        production = activation * inhibition * modifier + exogenous
        """
        # All nodes (including ENVIRONMENT) are 1.0 at WT baseline.
        # Exogenous supply is additive on top (default 0 = no treatment).

        # Gene modifier (default 1.0 for WT)
        gene_mod = gene_modifiers.get(eq.node, 1.0)
        if gene_mod == 0.0:
            gene_mod = self.config.ko_level

        # Compute activation (product of Hill activations; their mean with combine="mean")
        terms = [hill_activation(max(node_values.get(a, 1.0), self.config.activator_floor),
                                 self.config.K, self.config.n)
                 for a in eq.activators]
        activation = 1.0
        if terms and self.config.combine == "mean":
            activation = sum(terms) / len(terms)
        else:
            for term in terms:
                activation *= term

        # Compute inhibition (product of Hill inhibitions)
        inhibition = 1.0
        for inh in eq.inhibitors:
            val = node_values.get(inh, 1.0)
            # All inhibitors are active (no special ENVIRONMENT filtering)
            inhibition *= hill_inhibition(val, self.config.K, self.config.n)

        # gene_modifier applies to ALL node types (KO=0, KD=0.5, WT=1, OE=2)
        base_prod = activation * inhibition * gene_mod

        # Add exogenous supply
        exo_supply = 0.0
        for exo_node in eq.exogenous_positive:
            exo_supply += exogenous_supply.get(exo_node, 0.0)
        for exo_node in eq.exogenous_negative:
            exo_supply -= exogenous_supply.get(exo_node, 0.0)
        if eq.node in exogenous_supply:
            exo_supply += exogenous_supply[eq.node]

        return max(base_prod + exo_supply, 0.0)

    def simulate(
        self,
        gene_modifiers: Dict[str, float],
        exogenous_supply: Dict[str, float],
        debug: bool = False
    ) -> Tuple[Dict[str, float], bool, int]:
        """
        Run ODE simulation using Euler integration.

        dx/dt = production - decay
        where decay = x (linear decay with rate 1)

        At steady state: x = production

        Returns:
            node_values: Final steady-state values
            converged: Whether simulation converged
            time_steps: Number of time steps taken
        """
        # Initialize all nodes to 1.0 (WT baseline)
        values = {node: 1.0 for node in self.network.equations}

        # All nodes start at 1.0 (WT baseline). No special ENVIRONMENT handling.

        # Source nodes (no activators, no inhibitors): set to steady state
        # immediately. At ODE steady state x = production, and for source
        # nodes production is constant (gene_mod + exo), so no dynamics.
        for node in self.source_nodes:
            eq = self.network.equations[node]
            values[node] = self.compute_production(eq, values, gene_modifiers, exogenous_supply)

        converged = False
        num_steps = int(self.config.max_time / self.config.dt)

        for t_step in range(num_steps):
            max_change = 0.0
            new_values = {}

            for node, eq in self.network.equations.items():
                if node in self.source_nodes:
                    # Source nodes: no dynamics, value is constant
                    production = self.compute_production(eq, values, gene_modifiers, exogenous_supply)
                    new_values[node] = production
                    change = abs(production - values[node])
                else:
                    x = values[node]

                    # Compute production rate
                    production = self.compute_production(eq, values, gene_modifiers, exogenous_supply)

                    # Decay rate (linear decay with rate 1)
                    decay = x

                    # Euler integration: dx/dt = production - decay
                    dx = (production - decay) * self.config.dt
                    new_x = max(0.0, x + dx)  # Ensure non-negative
                    new_values[node] = new_x
                    change = abs(new_x - x)

                max_change = max(max_change, change)

            values = new_values

            if debug and t_step < 10:
                phenotype = self.network.phenotype_node
                print(f"  t={t_step*self.config.dt:.1f}: phenotype={values.get(phenotype, 0):.6f}, max_change={max_change:.8f}")

            if max_change < self.config.convergence_tolerance:
                converged = True
                return values, converged, t_step + 1

        return values, converged, num_steps

    def get_wt_baseline(self) -> Dict[str, float]:
        """Simulate wild-type (all gene modifiers = 1.0, no exogenous supply)."""
        values, _, _ = self.simulate({}, {})
        return values


class LogLinearSimulator:
    """First-order (log-space) response of the Hill model around wild type.

    log x = A log x + log(modifier) + log(1 + supply), solved exactly. A[i, j] is the Hill
    model's log-slope at wild type: n K^n / (K^n + 1) for an activator (divided by the number
    of activators with combine="mean") and -n / (K^n + 1) for an inhibitor. The changes of a
    multi-part test add up in log space, so no part can mask or switch off another. A knockout
    is simulated at max(ko_level, activator_floor), since log 0 is undefined. With ko_clamp (on by default) a
    knocked-out node's row loses its inputs (it is fixed at the knockout level), applied as a
    low-rank (Woodbury) update of the factorised wild-type matrix. Same interface as ODESimulator.
    """

    def __init__(self, network: AlgebraicNetwork, config: ODEConfig,
                 edge_scale: Optional[Dict[Tuple[str, str], float]] = None):
        """``edge_scale[(source, target)]`` multiplies that edge's slope (environment gates,
        ``GatedSimulator``); absent edges keep their full slope."""
        import math
        self._log, self._exp = math.log, math.exp
        edge_scale = edge_scale or {}
        self.network = network
        self.config = config
        self.nodes = list(network.equations)
        index = {node: i for i, node in enumerate(self.nodes)}
        K_n = config.K ** config.n
        act_slope = config.n * K_n / (K_n + 1)
        inh_slope = -config.n / (K_n + 1)
        size = len(self.nodes)
        # M = I - A, LU-factorised once; each test is then one forward and back substitution
        M = [[float(i == j) for j in range(size)] for i in range(size)]
        self._inputs = [dict() for _ in range(size)]   # row i of A, sparse: {j: slope}
        for node, eq in network.equations.items():
            i = index[node]
            acts = [a for a in eq.activators if a in index]
            share = act_slope / len(eq.activators) if (eq.activators and config.combine == "mean") else act_slope
            for a in acts:
                w = share * edge_scale.get((a, node), 1.0)
                M[i][index[a]] -= w
                self._inputs[i][index[a]] = self._inputs[i].get(index[a], 0.0) + w
            for h in eq.inhibitors:
                if h in index:
                    w = inh_slope * edge_scale.get((h, node), 1.0)
                    M[i][index[h]] -= w
                    self._inputs[i][index[h]] = self._inputs[i].get(index[h], 0.0) + w
        self._index = index
        self._unit_solves = {}                          # column c of M^-1, for clamping c
        self._lu, self._perm = self._factorise(M)

    @staticmethod
    def _factorise(M):
        size = len(M)
        perm = list(range(size))
        for k in range(size):
            pivot = max(range(k, size), key=lambda r: abs(M[r][k]))
            if abs(M[pivot][k]) < 1e-12:
                M[pivot][k] = 1e-12        # singular (a loop with gain exactly 1): nudge
            if pivot != k:
                M[k], M[pivot] = M[pivot], M[k]
                perm[k], perm[pivot] = perm[pivot], perm[k]
            for r in range(k + 1, size):
                f = M[r][k] / M[k][k]
                M[r][k] = f
                if f:
                    row_r, row_k = M[r], M[k]
                    for c in range(k + 1, size):
                        row_r[c] -= f * row_k[c]
        return M, perm

    def _solve(self, u):
        lu, size = self._lu, len(u)
        y = [u[p] for p in self._perm]
        for r in range(size):
            row = lu[r]
            y[r] -= sum(row[c] * y[c] for c in range(r))
        for r in range(size - 1, -1, -1):
            row = lu[r]
            y[r] = (y[r] - sum(row[c] * y[c] for c in range(r + 1, size))) / row[r]
        return y

    def simulate(self, gene_modifiers: Dict[str, float], exogenous_supply: Dict[str, float],
                 debug: bool = False, offsets: Optional[Dict[str, float]] = None
                 ) -> Tuple[Dict[str, float], bool, int]:
        """``offsets[node]`` is added to that node's log-space input (the form-B constant of a
        gated edge, ``GatedSimulator``), except on a knocked-out node that the clamp fixes at its
        knockout level."""
        floor = max(self.config.ko_level, self.config.activator_floor)
        offsets = offsets or {}
        knocked_out = {g for g, m in gene_modifiers.items() if m == 0.0} if self.config.ko_clamp else set()
        u = []
        for node in self.nodes:
            eq = self.network.equations[node]
            mod = gene_modifiers.get(node, 1.0)
            term = self._log(max(mod, floor))
            supply = exogenous_supply.get(node, 0.0)
            supply += sum(exogenous_supply.get(x, 0.0) for x in eq.exogenous_positive)
            supply -= sum(exogenous_supply.get(x, 0.0) for x in eq.exogenous_negative)
            term += self._log(max(1.0 + supply, self.config.activator_floor))
            if node not in knocked_out:
                term += offsets.get(node, 0.0)
            u.append(term)
        y = self._solve(u)
        if self.config.ko_clamp:
            clamped = [self._index[g] for g, m in gene_modifiers.items()
                       if m == 0.0 and g in self._index and self._inputs[self._index[g]]]
            if clamped:
                y = self._clamp(y, clamped)
        return {node: self._exp(max(min(v, 50.0), -50.0)) for node, v in zip(self.nodes, y)}, True, 1

    def _clamp(self, y, clamped):
        """Solution with the rows of the clamped nodes replaced by unit rows (no inputs).

        M' = M - U V^T with U = the clamped unit columns and V^T[c] = -A[c] (their inputs);
        Woodbury: x = y + Z w, Z = M^-1 U, (I - V^T Z) w = V^T y.
        """
        size = len(y)
        Z = []
        for c in clamped:
            if c not in self._unit_solves:
                self._unit_solves[c] = self._solve([float(r == c) for r in range(size)])
            Z.append(self._unit_solves[c])
        k = len(clamped)
        vt = [{j: -a for j, a in self._inputs[c].items()} for c in clamped]
        S = [[float(i == j) - sum(v * Z[j][m] for m, v in vt[i].items()) for j in range(k)] for i in range(k)]
        rhs = [sum(v * y[m] for m, v in vt[i].items()) for i in range(k)]
        w = _small_solve(S, rhs)
        return [y[r] + sum(Z[j][r] * w[j] for j in range(k)) for r in range(size)]

    def get_wt_baseline(self) -> Dict[str, float]:
        return self.simulate({}, {})[0]


def _small_solve(S, b):
    """Gaussian elimination with partial pivoting for the small clamp system."""
    k = len(b)
    A = [row[:] + [b[i]] for i, row in enumerate(S)]
    for col in range(k):
        piv = max(range(col, k), key=lambda r: abs(A[r][col]))
        if abs(A[piv][col]) < 1e-12:
            A[piv][col] = 1e-12
        A[col], A[piv] = A[piv], A[col]
        for r in range(col + 1, k):
            f = A[r][col] / A[col][col]
            for c in range(col, k + 1):
                A[r][c] -= f * A[col][c]
    x = [0.0] * k
    for r in range(k - 1, -1, -1):
        x[r] = (A[r][k] - sum(A[r][c] * x[c] for c in range(r + 1, k))) / A[r][r]
    return x


def gate_targets(network: AlgebraicNetwork) -> Dict[str, set]:
    """source -> the nodes it regulates, over equations only (a regulator named without an
    equation of its own is not part of the solve)."""
    targets: Dict[str, set] = {}
    for node, eq in network.equations.items():
        for src in list(eq.activators) + list(eq.inhibitors):
            if src in network.equations:
                targets.setdefault(src, set()).add(node)
    return targets


def covered_gates(network: AlgebraicNetwork, gates) -> Tuple[list, List[Dict[str, str]]]:
    """(gates that cover at least one edge of the equations, skipped ones with the reason)."""
    targets = gate_targets(network)
    kept, skipped = [], []
    for g in gates:
        hit = targets.get(g.node) if g.node is not None else (g.target in targets.get(g.source, ()))
        if hit:
            kept.append(g)
        else:
            skipped.append({"gid": g.gid, "reason": "covers no edges of the equations"})
    return kept, skipped


class GatedSimulator:
    """The log-linear model with environment gates (``gates.py``; spec 2026-11-03, form B).

    A gated edge j -> i with slope a and openness g (from the gating ENVIRONMENT node's value in
    the run) contributes ``a * (g * log x_j + (1 - g) * log x_j^WT(E))``, where x^WT(E) is wild
    type under the run's environment state (the ungated solution for the run's ENVIRONMENT
    inputs alone). A closed gate therefore blocks what a mutant or an upstream gene does to j,
    while the environment's own effect through j still passes. Gene-level gates cover every
    outgoing edge of their node; several gates on one edge multiply. ENVIRONMENT nodes are set by
    the run, so g is known before the solve: each run is still one linear solve, with one
    factorised matrix cached per set of edge scales. Same interface as LogLinearSimulator.
    """

    def __init__(self, network: AlgebraicNetwork, config: ODEConfig, gates, env_nodes):
        import math
        self._log = math.log
        self.network = network
        self.config = config
        self.gates = list(gates)
        self.env_nodes = set(env_nodes)
        self._plain = LogLinearSimulator(network, config)
        self.nodes = self._plain.nodes
        targets = gate_targets(network)
        self._covers = []
        for g in self.gates:
            if g.node is not None:
                edges = [(g.node, t) for t in sorted(targets.get(g.node, ()))]
            else:
                edges = [(g.source, g.target)] if g.target in targets.get(g.source, ()) else []
            self._covers.append((g, edges))
        self._cache: Dict[tuple, LogLinearSimulator] = {}

    def edge_scales(self, gene_modifiers: Dict[str, float], exogenous_supply: Dict[str, float]
                    ) -> Dict[Tuple[str, str], float]:
        """Each gated edge's openness in this run (edges fully open are left out)."""
        from gates import env_value, openness
        floor = max(self.config.ko_level, self.config.activator_floor)
        scale: Dict[Tuple[str, str], float] = {}
        for g, edges in self._covers:
            gv = openness(env_value(g.env, gene_modifiers, exogenous_supply, floor), g.open_value, g.closed_value)
            for e in edges:
                scale[e] = scale.get(e, 1.0) * gv
        return {e: v for e, v in scale.items() if v < 1.0}

    def simulate(self, gene_modifiers: Dict[str, float], exogenous_supply: Dict[str, float],
                 debug: bool = False) -> Tuple[Dict[str, float], bool, int]:
        scale = self.edge_scales(gene_modifiers, exogenous_supply)
        if not scale:
            return self._plain.simulate(gene_modifiers, exogenous_supply, debug)
        env_mods = {k: v for k, v in gene_modifiers.items() if k in self.env_nodes}
        env_supply = {k: v for k, v in exogenous_supply.items() if k in self.env_nodes}
        x_env = self._plain.simulate(env_mods, env_supply)[0]
        index, inputs = self._plain._index, self._plain._inputs
        offsets: Dict[str, float] = {}
        for (src, tgt), g in scale.items():
            slope = inputs[index[tgt]].get(index[src], 0.0)
            offsets[tgt] = offsets.get(tgt, 0.0) + (1.0 - g) * slope * self._log(x_env[src])
        key = tuple(sorted(scale.items()))
        sim = self._cache.get(key)
        if sim is None:
            sim = self._cache[key] = LogLinearSimulator(self.network, self.config, edge_scale=scale)
        return sim.simulate(gene_modifiers, exogenous_supply, debug, offsets=offsets)

    def get_wt_baseline(self) -> Dict[str, float]:
        return self.simulate({}, {})[0]


def make_simulator(network: AlgebraicNetwork, config: ODEConfig, gates=None, env_nodes=None):
    """The simulator for config.model ("hill" = the ODE, "loglinear" = its log-space response).
    Environment gates apply to the log-linear model only (GatedSimulator); the Hill model ignores
    them (gates in Hill, algebraic and RWR are Plan 2)."""
    if config.model == "loglinear":
        if gates:
            return GatedSimulator(network, config, gates, env_nodes or set())
        return LogLinearSimulator(network, config)
    return ODESimulator(network, config)


# ============================================================================
# HELPER: Extract edges from equations for path length measurement
# ============================================================================
def extract_edges_from_equations(network: AlgebraicNetwork) -> List[Tuple[str, str]]:
    """Build edge list from equation activators/inhibitors for path measurement."""
    edges = []
    for node, eq in network.equations.items():
        for a in eq.activators:
            edges.append((a, node))
        for i in eq.inhibitors:
            edges.append((i, node))
    return edges


# ============================================================================
# HELPER: Write ode_equations.json
# ============================================================================
def write_ode_equations(network: AlgebraicNetwork, config: ODEConfig,
                        accuracy: float, output_path: str) -> None:
    """
    Write ode_equations.json documenting the propagation rule used for each node.

    Output format:
    {
      "metadata": { "method": "ODE_loglinear" | "ODE_Hill", "K": ..., "n": ..., "accuracy": ... },
      "equations": [ { "node": ..., "activators": [...], "inhibitors": [...], "formula": ... }, ... ]
    }
    """
    loglinear = config.model == "loglinear"
    equations_list = []
    for node, eq in network.equations.items():
        if loglinear:
            terms = [f"a*ln({a})" for a in eq.activators] + [f"-b*ln({h})" for h in eq.inhibitors]
            formula = f"ln {node} = " + " + ".join(terms + ["ln(gene_modifier)", "ln(1 + exogenous)"])
        else:
            act_part = f"prod(f({', '.join(eq.activators)}))" if eq.activators else "1.0"
            inh_part = f"prod(g({', '.join(eq.inhibitors)}))" if eq.inhibitors else "1.0"
            formula = f"{node} = {act_part} * {inh_part} * gene_modifier + exogenous"

        equations_list.append({
            "node": node,
            "activators": eq.activators,
            "inhibitors": eq.inhibitors,
            "formula": formula
        })

    rule = formulas(config)
    metadata = {
        "method": "ODE_loglinear" if loglinear else "ODE_Hill",
        "K": config.K,
        "n": config.n,
        "accuracy": round(accuracy, 1),
        "hill_activation_formula": rule["activation_formula"],
        "hill_inhibition_formula": rule["inhibition_formula"],
        "ode_dynamics": ("log-linear response around wild type, solved exactly; changes add up in log space"
                         + ("; a knocked-out node is fixed at 0.01 and no longer responds to its regulators"
                            if config.ko_clamp else "")
                         if loglinear else "dx/dt = production - x; at steady state x = production"),
        "direction_threshold": config.direction_threshold,
    }
    if not loglinear:
        metadata.update(dt=config.dt, max_time=config.max_time, convergence_tolerance=config.convergence_tolerance)
    doc = {"metadata": metadata, "equations": equations_list}

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(doc, f, indent=2)


# ============================================================================
# VALIDATION ENGINE
# ============================================================================
class Validator:
    """Validates network against perturbation tests using ODE simulation."""

    def __init__(self, simulator: ODESimulator, config: ODEConfig,
                 full_state: bool = False):
        self.simulator = simulator
        self.config = config
        self.full_state = full_state
        self.wt_values = simulator.get_wt_baseline()

    def run_perturbation(self, pert: Perturbation) -> TestResult:
        """Run a single perturbation test and return the result."""
        phenotype = pert.phenotype_node or self.simulator.network.phenotype_node

        # WT baseline value
        wt_phenotype = self.wt_values.get(phenotype, 1.0)

        # Determine baseline based on comparison type
        if pert.comparison_baseline == 'WT' or pert.comparison_baseline == 'wt':
            baseline_values = self.wt_values
        elif (pert.comparison_baseline == 'condition'
              or (pert.comparison_baseline == 'epistasis' and pert.baseline_modifiers)):
            # Epistasis: baseline is the simpler perturbation (e.g., single mutant)
            baseline_values, _, _ = self.simulator.simulate(
                pert.baseline_modifiers, pert.baseline_exogenous)
        else:
            # For rescue tests, compute mutant baseline (without exogenous)
            baseline_values, _, _ = self.simulator.simulate(pert.gene_modifiers, pert.baseline_exogenous)

        baseline_phenotype = baseline_values.get(phenotype, 1.0)

        # Run perturbed simulation
        perturbed_values, converged, time_steps = self.simulator.simulate(
            pert.gene_modifiers,
            pert.exogenous_supply
        )
        perturbed_phenotype = perturbed_values.get(phenotype, 1.0)

        # Calculate ratio and classify direction using shared function
        if baseline_phenotype != 0:
            ratio = perturbed_phenotype / baseline_phenotype
        else:
            ratio = float('inf') if perturbed_phenotype > 0 else 1.0

        predicted = classify_direction(ratio, self.config.direction_threshold)
        log2fc = safe_log2(ratio) if ratio != float('inf') else float('inf')

        # Determine the primary gene modifier value
        gene_modifier_val = 1.0
        if pert.gene_modifiers:
            gene_modifier_val = list(pert.gene_modifiers.values())[0]

        # Build steady-state dumps if requested
        ss_wt = None
        ss_perturbed = None
        if self.full_state:
            ss_wt = dict(self.wt_values)
            ss_perturbed = dict(perturbed_values)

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
            gene_modifier=gene_modifier_val,
            exogenous_node=exo_node,
            exogenous_value=exo_value,
            wt_value=wt_phenotype,
            perturbed_value=perturbed_phenotype,
            comparison_baseline=pert.comparison_baseline,
            comparison_baseline_value=baseline_phenotype,
            ratio=ratio,
            log2_fold_change=log2fc,
            direction_threshold=self.config.direction_threshold,
            predicted_direction=predicted,
            expected_direction=pert.expected_direction,
            correct=(predicted == pert.expected_direction),
            phenotype_node=phenotype,
            converged=converged,
            iterations=time_steps,
            evidence_sentence=pert.evidence_sentence,
            evidence_doi=pert.evidence_doi,
            steady_state_wt=ss_wt,
            steady_state_perturbed=ss_perturbed,
            steady_state_reference=dict(baseline_values) if self.full_state else None,
        )

    def validate_all(
        self,
        perturbations: List[Perturbation],
        edges: List[Tuple[str, str]] = None,
        progress=None
    ) -> Tuple[List[TestResult], List[Perturbation]]:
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

            # Check if perturbed genes/nodes actually exist in the network
            # This ensures fair comparison across all validation methods
            network_nodes = set(self.simulator.network.equations.keys())
            genes_in_network = False
            for gene in pert.gene_modifiers:
                if gene in network_nodes:
                    genes_in_network = True
                    break
            for node in pert.exogenous_supply:
                if node in network_nodes:
                    genes_in_network = True
                    break

            if not genes_in_network:
                skipped.append(pert)
                continue

            result = self.run_perturbation(pert)

            # Add complexity scoring
            complexity_score, complexity_label = score_perturbation_complexity(pert)
            result.complexity_score = complexity_score
            result.complexity_label = complexity_label

            # Add path length measurement
            if edges is not None:
                perturbed_nodes = [g for g in pert.gene_modifiers if g in network_nodes]
                if not perturbed_nodes:
                    perturbed_nodes = [n for n in pert.exogenous_supply if n in network_nodes]
                phenotype = pert.phenotype_node or self.simulator.network.phenotype_node
                path_len, path = measure_path_length(edges, perturbed_nodes, phenotype)
                result.path_length = path_len
                result.path = path

            results.append(result)
            if progress is not None:
                progress(result, pert)

        return results, skipped


# ============================================================================
# MAIN VALIDATION FUNCTION
# ============================================================================
def _input_paths(network_dir: str, paths: Optional[best_model.ModelPaths]):
    """(equations, tests, error): the baseline files as before, or one iteration's
    snapshots; error names the missing file (None when both exist)."""
    base_path = Path(network_dir)
    if paths is None or paths.iteration is None:
        equations_path = find_equations_path(network_dir)
        if not equations_path:
            return None, None, f"Equations file not found in: {base_path / 'network'}"
        perturbations_path = find_perturbations_path(network_dir)
        if not perturbations_path:
            return None, None, f"Perturbations file not found in {base_path / 'data'}"
        return equations_path, perturbations_path, None
    if not paths.equations.exists():
        return None, None, f"Equations file not found: {paths.equations}"
    if not paths.tests.exists():
        return None, None, f"Tests snapshot not found: {paths.tests}"
    return paths.equations, paths.tests, None


def _gates_for(paths: Optional[best_model.ModelPaths], equations_path, perturbations_path):
    """(resolved gates, skipped gates, ENVIRONMENT nodes, whether the network has gates) for the
    model at ``paths``: gates are read from its network.json (or the iteration's network
    snapshot) and their levels from the raw encoded tests (``gates.resolve_levels``)."""
    import light_io
    from gates import load_gates, resolve_levels
    env = environment_nodes(str(equations_path))
    net_path = paths.network if paths is not None else None
    gates = load_gates(net_path) if net_path is not None else []
    if not gates:
        return [], [], env, False
    network = light_io.read_raw(str(net_path))
    raw = light_io.read_raw(str(perturbations_path))
    tests = raw.get("perturbations", []) if isinstance(raw, dict) else raw
    resolved, skipped = resolve_levels(gates, tests, network)
    return resolved, skipped, env, True


def _gate_row(g) -> Dict[str, Any]:
    target = {"n": g.node} if g.node is not None else {"s": g.source, "t": g.target}
    return {"gid": g.gid, **target, "e": g.env, "on": g.on,
            "open_value": g.open_value, "closed_value": g.closed_value}


def _add_ungated_columns(csv_path: Path, ungated: Dict[str, TestResult]) -> None:
    """Append predicted_direction_ungated and correct_ungated to the results CSV."""
    import csv
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or []) + ["predicted_direction_ungated", "correct_ungated"]
        rows = list(reader)
    for r in rows:
        u = ungated.get(r.get("test_id"))
        r["predicted_direction_ungated"] = u.predicted_direction if u else ""
        r["correct_ungated"] = str(u.correct) if u else ""
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _loop_check(network: AlgebraicNetwork, config: ODEConfig) -> Optional[Dict[str, Any]]:
    """loop_gain.check for the log-linear model (None for Hill, which has no linear solve).
    Checked on the ungated matrix: gates only change some runs."""
    if config.model != "loglinear":
        return None
    return loop_gain.check(network.equations, config.K, config.n, combine=config.combine)


def validate_network(network_dir: str, K: float = 1.0, n: int = 2,
                     csv_export: bool = False, full_state: bool = False,
                     *, paths: Optional[best_model.ModelPaths] = None,
                     variant: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Validate a single network directory using ODE simulation.

    Args:
        network_dir: Path to network directory
        K: Hill constant (default 1.0)
        n: Hill coefficient (default 2)
        csv_export: If True, export results as CSV
        full_state: If True, capture full steady-state node values
        paths: None = the baseline (network/, data/, validation/), as before;
               best_model.iteration_paths(net, N) = refinement/iteration_N/
               (snapshots read there, CSV / steady-state outputs written there)

    Returns:
        Validation report dictionary
    """
    base_path = Path(network_dir)
    if paths is None:
        paths = best_model.baseline_paths(base_path)

    equations_path, perturbations_path, error = _input_paths(network_dir, paths)
    if error:
        return {"error": error}

    print(f"\n{'='*70}")
    print(f"ODE VALIDATION: {base_path.name}")
    print(f"{'='*70}")
    print(f"Model: {paths.label}")

    # Load network using shared loader
    print(f"Loading network from: {equations_path}")
    network = load_equations(str(equations_path))
    print(f"  Loaded {len(network.equations)} equations")
    print(f"  Phenotype node: {network.phenotype_node}")

    # Load perturbations using shared loader
    print(f"Loading perturbations from: {perturbations_path}")
    all_perturbations = load_perturbations(str(perturbations_path),
                                           environment_nodes(str(equations_path)))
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

    # Extract edges for path length measurement
    edges = extract_edges_from_equations(network)

    # Create simulator and validator (variant: model / combine / ko_level, ODEConfig)
    config = ODEConfig(K=K, n=n, **(variant or {}))

    print(f"\nODE parameters:")
    print(f"  propagation: {config.model}")
    print(f"  K (Hill constant): {config.K}")
    print(f"  n (Hill coefficient): {config.n}")
    print(f"  dt: {config.dt}")
    print(f"  max_time: {config.max_time}")
    print(f"  convergence_tolerance: {config.convergence_tolerance}")
    print(f"  direction_threshold: {config.direction_threshold}")

    # Environment gates (gates.py): applied by the log-linear model only; the ungated score is
    # computed beside the gated one so a gate's effect is measured within this network
    gates, gate_skipped, env_nodes, has_gates = _gates_for(paths, equations_path, perturbations_path)
    gates, uncovered = covered_gates(network, gates)
    gate_skipped = gate_skipped + uncovered
    use_gates = gates if config.model == "loglinear" else []
    if has_gates:
        print(f"  gates: {len(use_gates)} applied, {len(gate_skipped)} skipped"
              + ("" if config.model == "loglinear" else " (the Hill model does not apply gates)"))

    loop = _loop_check(network, config)
    if loop and loop["invalid"]:
        print(f"  WARNING: a positive feedback loop has gain >= 1 at K={config.K}, n={config.n} "
              f"(real eigenvalue {loop['largest_real_eigenvalue']}; {', '.join(loop['loop_nodes'])}): "
              f"predictions through it are noise or reversed (loop_gain.py)")

    simulator = make_simulator(network, config, use_gates, env_nodes)
    validator = Validator(simulator, config, full_state=full_state)

    # Run validation
    print(f"\nRunning ODE validation...")
    progress = ValidationProgress(paths.results_dir, "ODE")
    progress.begin("simulation", len(perturbations), parameters={"K":K,"n":n})
    results, skipped = validator.validate_all(perturbations, edges=edges, progress=progress.result)
    ungated: Dict[str, TestResult] = {}
    if use_gates:
        plain_results, _ = Validator(make_simulator(network, config), config).validate_all(perturbations, edges=edges)
        ungated = {r.test_id: r for r in plain_results}

    print(f"  Tested: {len(results)}")
    print(f"  Skipped (not in network): {len(skipped)}")

    if len(results) == 0:
        return {
            "error": "No perturbation tests could be executed",
            "network": base_path.name,
            "skipped": len(skipped)
        }

    # Calculate metrics using shared function (includes FRS when counts provided)
    n_nodes = len(network.equations)
    n_edges = len(edges)
    metrics = calculate_metrics(results, n_nodes=n_nodes, n_edges=n_edges)

    # Bootstrap confidence intervals
    ci = bootstrap_confidence_intervals(results)

    # Print results
    print(f"\n{'='*50}")
    print("ODE RESULTS SUMMARY")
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
            print(f"  {f.test_id}: expected={f.expected_direction}, predicted={f.predicted_direction}, ratio={f.ratio:.4f}")
        if len(failures) > 15:
            print(f"  ... and {len(failures) - 15} more failures")

    # Export CSV if requested (validation/, or the iteration's own folder)
    if csv_export:
        csv_path = paths.results_dir / 'ode_validation_results.csv'
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        export_results_csv(results, str(csv_path))
        if ungated:
            _add_ungated_columns(csv_path, ungated)
        print(f"\nCSV exported to: {csv_path}")

    # Export full steady-state dump if requested
    if full_state:
        dump_path = paths.results_dir / 'ode_steady_state_dump.json'
        dump_path.parent.mkdir(parents=True, exist_ok=True)
        export_steady_state_dump(results, str(dump_path))
        print(f"Steady-state dump saved to: {dump_path}")

    # Build v1.0 schema-compliant report
    report = build_validation_report(
        network_name=base_path.name,
        phenotype=network.metadata.get('phenotype', 'unknown'),
        species=network.metadata.get('species', 'unknown'),
        method=method_label(config),
        parameters={
            'K': config.K,
            'n': config.n,
            'dt': config.dt,
            'max_time': config.max_time,
            'convergence_tolerance': config.convergence_tolerance,
            'direction_threshold': config.direction_threshold,
            'activator_floor': config.activator_floor,
        },
        results=results,
        total_perturbations=len(all_perturbations),
        skipped=len(skipped),
        skipped_tests=[p.test_id for p in skipped],
        duplicate_tests=duplicate_ids,
        conflicting_tests=conflict_sets, self_baseline_tests=self_baseline_ids,
        unknown_modifier_nodes=collect_unknown_modifier_nodes(
            perturbations, results, network.equations.keys()),
        total_equations=len(network.equations),
        n_nodes=n_nodes,
        n_edges=n_edges,
        hill_formulas=formulas(config),
    )
    if loop is not None:
        report["loop_check"] = loop
    if has_gates:
        report["gates"] = {"applied": [_gate_row(g) for g in use_gates], "skipped": gate_skipped,
                           "model_supports_gates": config.model == "loglinear"}
    if ungated:
        report["ungated_metrics"] = calculate_metrics(list(ungated.values()), n_nodes=n_nodes, n_edges=n_edges)
        for row in report["detailed_results"]:
            u = ungated.get(row.get("test_id"))
            if u is not None:
                row["predicted_direction_ungated"] = u.predicted_direction
                row["correct_ungated"] = u.correct

    return report


SWEEP_K = (0.1, 0.5, 1.0, 2.0, 5.0, 10.0)
SWEEP_N = (1, 2, 3, 4)


def run_sensitivity_analysis(network_dir: str,
                             csv_export: bool = False,
                             full_state: bool = False,
                             *, paths: Optional[best_model.ModelPaths] = None,
                             variant: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Run sensitivity analysis for ODE parameters (K and n).

    Sweeps:
    - K: [0.1, 0.5, 1.0, 2.0, 5.0, 10.0]
    - n: [1, 2, 3, 4]

    Returns best parameters and full results grid.
    """
    base_path = Path(network_dir)

    # Parameter ranges
    K_values = list(SWEEP_K)
    n_values = list(SWEEP_N)

    print(f"\n{'='*70}")
    print(f"ODE SENSITIVITY ANALYSIS: {base_path.name}")
    print(f"{'='*70}")
    print(f"Sweeping K: {K_values}")
    print(f"Sweeping n: {n_values}")
    print(f"Total combinations: {len(K_values) * len(n_values)}")

    results_grid = []
    best_accuracy = -1
    best_params = {'K': 1.0, 'n': 2}
    best_report = None
    fallback = []                         # grid points a positive loop makes unsolvable
    held = held_out_ids(base_path)
    selected_paths = paths or best_model.baseline_paths(base_path)
    excluded = ungrounded_selection_ids(base_path, selected_paths.tests)
    progress = ValidationProgress(selected_paths.results_dir, "ODE")
    progress.begin("sweep", len(K_values) * len(n_values))


    for K in K_values:
        for n in n_values:
            # Run validation silently
            report = validate_network_silent(str(network_dir), K=K, n=n, paths=paths, variant=variant)

            if 'error' in report:
                progress.sweep({'K':K,'n':n}, None, valid=False)
                continue

            accuracy = report['metrics']['overall_accuracy']
            selection = selection_fit(report, held, excluded)
            kappa = report['metrics']['cohens_kappa']
            mcc = report['metrics']['mcc']

            loop_invalid = bool(report.get('loop_check', {}).get('invalid'))
            progress.sweep({'K':K,'n':n}, round(selection,1), valid=not loop_invalid)
            results_grid.append({
                'K': K,
                'n': n,
                'accuracy': accuracy,
                'selection_fit': round(selection, 1),
                'kappa': kappa,
                'mcc': mcc,
                **({'loop_invalid': True} if loop_invalid else {})
            })
            if loop_invalid:
                # a positive loop with gain >= 1: the solve is singular or reversed here, so its
                # fit is not a property of the network (loop_gain.py); never chosen
                fallback.append((selection, K, n, report))
                continue

            if selection > best_accuracy:
                best_accuracy = selection
                best_params = {'K': K, 'n': n}
                best_report = report

    loop_fallback = False
    if best_report is None and fallback:
        # every grid point is unsolvable: keep the old choice (best fit), and say so
        loop_fallback = True
        for selection, K, n, report in fallback:
            if selection > best_accuracy:
                best_accuracy, best_params, best_report = selection, {'K': K, 'n': n}, report
        print("WARNING: a positive feedback loop has gain >= 1 at every K, n of the sweep; "
              "the chosen parameters are not solvable through it (loop_gain.py)")

    # Print results grid
    print(f"\n{'='*50}")
    print("SENSITIVITY RESULTS")
    print(f"{'='*50}")
    print(f"{'K':>8} {'n':>4} {'Fit':>10} {'Kappa':>10} {'MCC':>10}")
    print("-" * 45)
    for r in results_grid:
        marker = " *" if r['K'] == best_params['K'] and r['n'] == best_params['n'] else ""
        if r.get('loop_invalid'):
            marker += " (loop gain >= 1: not chosen)"
        print(f"{r['K']:>8.1f} {r['n']:>4} {r['accuracy']:>9.1f}% {r['kappa']:>10.4f} {r['mcc']:>10.4f}{marker}")

    print(f"\nBest parameters: K={best_params['K']}, n={best_params['n']}")
    print(f"Best fit on the shown tests whose phenotype changed (held-back fifth excluded): {best_accuracy:.1f}%")

    # Re-run the best parameters through the full report builder: the silent sweep report
    # lacks the metadata validate_schema.py requires (flash_p_version, phenotype, species),
    # and csv/full-state output is written by this run when requested.
    if best_report:
        best_report = validate_network(
            str(network_dir), K=best_params['K'], n=best_params['n'],
            csv_export=csv_export, full_state=full_state, paths=paths, variant=variant
        )

    # Build sensitivity report
    sensitivity_report = {
        'network': base_path.name,
        'method': method_label(ODEConfig(**(variant or {}))) + ' - Sensitivity Analysis',
        'parameter_ranges': {
            'K': K_values,
            'n': n_values
        },
        'results_grid': results_grid,
        'loop_invalid_points': sum(1 for r in results_grid if r.get('loop_invalid')),
        **({'loop_fallback': True} if loop_fallback else {}),
        'best_parameters': best_params,
        'best_accuracy': best_model.fit_of(best_report) if best_model.fit_of(best_report) is not None else best_accuracy,
        'selected_on': 'visible grounded tests (held-back and ungrounded excluded)',
        'selection_excluded_ungrounded': len(excluded),
        'best_report': best_report
    }

    return sensitivity_report


def validate_network_silent(network_dir: str, K: float = 1.0, n: int = 2,
                            *, paths: Optional[best_model.ModelPaths] = None,
                            variant: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run validation without printing (for sensitivity analysis)."""
    base_path = Path(network_dir)

    equations_path, perturbations_path, error = _input_paths(network_dir, paths)
    if error:
        return {"error": error}

    network = load_equations(str(equations_path))
    perturbations, duplicate_ids = split_duplicates(load_perturbations(
        str(perturbations_path), environment_nodes(str(equations_path))))
    # Tests that share a simulation but not an expected direction: no model fits the set
    perturbations, conflict_sets = split_conflicts(perturbations)
    # A test whose baseline is its own perturbed state is "no change" under any network
    perturbations, self_baseline_ids = split_self_baseline(perturbations)

    # Extract edges for path length measurement
    edges = extract_edges_from_equations(network)

    config = ODEConfig(K=K, n=n, **(variant or {}))
    loop = _loop_check(network, config)
    gates, _skipped, env_nodes, _has = _gates_for(paths or best_model.baseline_paths(base_path),
                                                  equations_path, perturbations_path)
    gates, _uncovered = covered_gates(network, gates)
    simulator = make_simulator(network, config, gates if config.model == "loglinear" else [], env_nodes)
    validator = Validator(simulator, config)

    results, skipped = validator.validate_all(perturbations, edges=edges)

    if len(results) == 0:
        return {"error": "No perturbation tests could be executed"}

    metrics = calculate_metrics(
        results, n_nodes=len(network.equations), n_edges=len(edges),
        skipped_tests=[p.test_id for p in skipped],
        unknown_modifier_nodes=collect_unknown_modifier_nodes(
            perturbations, results, network.equations.keys()),
        duplicate_tests=duplicate_ids,
        conflicting_tests=conflict_sets, self_baseline_tests=self_baseline_ids,
    )
    failures = [r for r in results if not r.correct]

    return {
        'network': base_path.name,
        'parameters': {'K': K, 'n': n},
        'metrics': metrics,
        'tested': len(results),
        'skipped': len(skipped),
        'hill_formulas': formulas(config),
        **({'loop_check': loop} if loop is not None else {}),
        'failures': [format_detailed_result(f) for f in failures],
        'detailed_results': [format_detailed_result(r) for r in results]
    }


# <pipeline root>/networks — this file lives in <pipeline root>/Agent/shared/
DEFAULT_NETWORKS_DIR = Path(__file__).resolve().parent.parent.parent / 'networks'


def main():
    """Main entry point."""
    if len(sys.argv) < 2:
        print(__doc__)
        print("\nUsage: python ode_validator.py <network_dir> [--K value] [--n value]")
        print("       python ode_validator.py <network_dir> --sensitivity")
        print("       python ode_validator.py <network_dir> --csv --full-state")
        print("       python ode_validator.py <network_dir> --iteration N [--sensitivity]")
        print("       python ode_validator.py --all [--sensitivity] [--csv] [--full-state]")
        print("       add --propagation hill|loglinear to choose the model (default: the reported one, PROPAGATION)")
        sys.exit(1)

    # Parse optional parameters
    K = 1.0
    n = 2
    sensitivity = False
    csv_export = False
    full_state = False
    iteration = None
    propagation = PROPAGATION
    validation_equations = False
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
        elif args[i] == '--K' and i + 1 < len(args):
            K = float(args[i + 1])
            i += 2
        elif args[i] == '--n' and i + 1 < len(args):
            n = int(args[i + 1])
            i += 2
        elif args[i] == '--propagation':
            value = args[i + 1] if i + 1 < len(args) else ''
            if value not in ('hill', 'loglinear'):
                print("Error: --propagation must be hill or loglinear.", file=sys.stderr)
                sys.exit(2)
            propagation = value
            i += 2
        elif args[i] == '--validation-equations':
            validation_equations = True
            i += 1
        elif args[i] == '--sensitivity':
            sensitivity = True
            i += 1
        elif args[i] == '--csv':
            csv_export = True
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
            if d.is_dir() and (d / 'network' / 'algebraic_equations.json').exists()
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
        ode_eq_path = (out_dir if paths or validation_equations else network_dir / 'network') / 'ode_equations.json'
        eq_path = paths.equations if paths else find_equations_path(str(network_dir))

        if sensitivity:
            # Run sensitivity analysis
            report = run_sensitivity_analysis(
                str(network_dir), csv_export=csv_export, full_state=full_state, paths=paths,
                variant={"model": propagation})
            all_reports.append(report)

            if 'error' in report or not report.get('best_report'):
                print(f"Error: {report.get('error', 'sensitivity run produced no best report')} — results not written")
                failures += 1
                continue

            # Save sensitivity report
            output_path = out_dir / 'ode_sensitivity_results.json'
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                # Light: drop embedded best_report (duplicates ode_validation_results.json)
                json.dump({k: v for k, v in report.items() if k != 'best_report'}, f, indent=2)
            print(f"\nSensitivity report saved to: {output_path}")

            # Also save best result as main validation
            if report.get('best_report'):
                best_output = out_dir / 'ode_validation_results.json'
                with open(best_output, 'w', encoding='utf-8') as f:
                    json.dump(report['best_report'], f, indent=2)

                # Write ode_equations.json for best parameters
                best_K = report['best_parameters']['K']
                best_n = report['best_parameters']['n']
                best_accuracy = report['best_accuracy']
                # Reload network to write equations
                if eq_path:
                    net = load_equations(str(eq_path))
                    best_config = ODEConfig(K=best_K, n=best_n, model=propagation)
                    write_ode_equations(net, best_config, best_accuracy, str(ode_eq_path))
                    print(f"ODE equations saved to: {ode_eq_path}")
        else:
            report = validate_network(
                str(network_dir), K=K, n=n,
                csv_export=csv_export, full_state=full_state, paths=paths,
                variant={"model": propagation})
            all_reports.append(report)

            # Save individual report
            output_path = out_dir / 'ode_validation_results.json'
            if 'error' in report:
                # Never replace existing valid results with an error payload.
                print(f"Error: {report['error']} — results not written")
                failures += 1
                continue
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(report, f, indent=2)
            print(f"\nODE report saved to: {output_path}")

            # Write ode_equations.json
            if 'error' not in report:
                if eq_path:
                    net = load_equations(str(eq_path))
                    config = ODEConfig(K=K, n=n, model=propagation)
                    accuracy = report.get('metrics', {}).get('overall_accuracy', 0.0)
                    write_ode_equations(net, config, accuracy, str(ode_eq_path))
                    print(f"ODE equations saved to: {ode_eq_path}")

    # Print comparison summary
    if len(all_reports) > 1:
        print(f"\n{'='*70}")
        if sensitivity:
            print("ODE SENSITIVITY ANALYSIS SUMMARY")
            print(f"{'='*70}")
            print(f"{'Network':<40} {'Best K':>8} {'Best n':>6} {'Fit':>10}")
            print("-" * 70)
            for r in all_reports:
                if 'error' not in r and 'best_parameters' in r:
                    print(f"{r['network']:<40} {r['best_parameters']['K']:>8.1f} {r['best_parameters']['n']:>6} {r['best_accuracy']:>9.1f}%")
        else:
            print("ODE CROSS-NETWORK COMPARISON")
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
