"""Gated log-linear simulator, form B (spec §4): at g = 0 a gated input is held at its wild-type
value for the test's environment state; at g = 1 it is as now."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Agent" / "shared"))

from gates import ResolvedGate  # noqa: E402
from ode_validator import GatedSimulator, LogLinearSimulator, ODEConfig, make_simulator  # noqa: E402
from validation_common import AlgebraicNetwork, Equation  # noqa: E402

CFG = ODEConfig(K=1.0, n=1)
ENV = {"E", "E2", "High_Temperature"}


def net(equations):
    eqs = {node: Equation(node=node, node_type="E" if node in ENV else "G", activators=acts, inhibitors=inhs)
           for node, (acts, inhs) in equations.items()}
    return AlgebraicNetwork(metadata={}, equations=eqs, phenotype_node="P")


def gate(node=None, env="E", open_value=0.5, closed_value=1.0, source=None, target=None, gid="G001"):
    return ResolvedGate(gid=gid, env=env, on="x", node=node, source=source, target=target,
                        open_value=open_value, closed_value=closed_value)


def log_ratio(sim, mods, env_mods=None, supply=None):
    """log(P perturbed / P in wild type under the same environment)."""
    env_mods, supply = env_mods or {}, supply or {}
    pert = sim.simulate({**env_mods, **mods}, supply)[0]["P"]
    base = sim.simulate(dict(env_mods), supply)[0]["P"]
    return math.log(pert / base)


# E and G both feed P; G is gated to act only under short day (E = 0.5)
PARALLEL = {"E": ([], []), "G": ([], []), "P": (["E", "G"], [])}


def test_closed_gate_knockout_predicts_no_change():
    sim = GatedSimulator(net(PARALLEL), CFG, [gate(node="G")], ENV)
    assert abs(log_ratio(sim, {"G": 0.0})) < 1e-9                      # E at 1.0: gate closed


def test_open_gate_knockout_has_its_ungated_effect():
    sim = GatedSimulator(net(PARALLEL), CFG, [gate(node="G")], ENV)
    plain = LogLinearSimulator(net(PARALLEL), CFG)
    got = log_ratio(sim, {"G": 0.0}, {"E": 0.5})
    assert abs(got - log_ratio(plain, {"G": 0.0}, {"E": 0.5})) < 1e-9 and got < 0


def test_open_gate_equals_ungated_everywhere():
    sim = GatedSimulator(net(PARALLEL), CFG, [gate(node="G")], ENV)
    plain = LogLinearSimulator(net(PARALLEL), CFG)
    a, b = sim.simulate({"G": 0.0, "E": 0.5}, {})[0], plain.simulate({"G": 0.0, "E": 0.5}, {})[0]
    assert all(abs(a[k] - b[k]) < 1e-9 for k in a)


# E regulates G, G feeds P; G acts only at wild type (closed under short day)
CHAIN = {"E": ([], []), "K": ([], []), "G": (["E", "K"], []), "P": (["G"], [])}


def test_environment_effect_through_gated_gene_survives():
    sim = GatedSimulator(net(CHAIN), CFG, [gate(node="G", open_value=1.0, closed_value=0.5)], ENV)
    plain = LogLinearSimulator(net(CHAIN), CFG)
    env_effect = lambda s: math.log(s.simulate({"E": 0.5}, {})[0]["P"] / s.simulate({}, {})[0]["P"])
    assert abs(env_effect(sim) - env_effect(plain)) < 1e-9 and env_effect(sim) < 0


def test_upstream_gene_blocked_by_closed_gate():
    sim = GatedSimulator(net(CHAIN), CFG, [gate(node="G", open_value=1.0, closed_value=0.5)], ENV)
    plain = LogLinearSimulator(net(CHAIN), CFG)
    assert abs(log_ratio(sim, {"K": 0.0}, {"E": 0.5})) < 1e-9
    assert abs(log_ratio(sim, {"K": 0.0}) - log_ratio(plain, {"K": 0.0})) < 1e-9


def test_knockout_of_node_fed_by_gated_edge_stays_clamped():
    feed = {"E": ([], []), "G": ([], []), "H": (["G"], []), "P": (["H"], [])}
    sim = GatedSimulator(net(feed), CFG, [gate(node="G", open_value=1.0, closed_value=0.5)], ENV)
    h = sim.simulate({"H": 0.0, "E": 0.5, "G": 2.0}, {})[0]["H"]
    assert abs(h - CFG.activator_floor) < 1e-12


def test_edge_level_gate_leaves_other_edges():
    both = {"E": ([], []), "G": ([], []), "Q": (["G"], []), "P": (["G", "Q"], [])}
    via_q = {"E": ([], []), "G": ([], []), "Q": (["G"], []), "P": (["Q"], [])}
    sim = GatedSimulator(net(both), CFG, [gate(source="G", target="P", open_value=0.5, closed_value=1.0)], ENV)
    only_q = LogLinearSimulator(net(via_q), CFG)
    got = log_ratio(sim, {"G": 0.0})
    assert abs(got - log_ratio(only_q, {"G": 0.0})) < 1e-9 and got < 0


def test_two_gates_multiply():
    two = {"E": ([], []), "E2": ([], []), "G": ([], []), "P": (["G"], [])}
    gates = [gate(node="G", env="E", gid="G001"), gate(node="G", env="E2", gid="G002")]
    sim = GatedSimulator(net(two), CFG, gates, ENV)
    plain = LogLinearSimulator(net(two), CFG)
    half = {"E": math.sqrt(0.5), "E2": math.sqrt(0.5)}                 # each gate half open
    ratio = log_ratio(sim, {"G": 0.0}, half) / log_ratio(plain, {"G": 0.0}, half)
    assert abs(ratio - 0.25) < 1e-9


def test_supply_encoded_environment_node():
    heat = {"High_Temperature": ([], []), "G": ([], []), "P": (["High_Temperature", "G"], [])}
    sim = GatedSimulator(net(heat), CFG, [gate(node="G", env="High_Temperature", open_value=2.0,
                                               closed_value=1.0)], ENV)
    plain = LogLinearSimulator(net(heat), CFG)
    hot = {"High_Temperature": 1.0}
    assert abs(log_ratio(sim, {"G": 0.0}, supply=hot) - log_ratio(plain, {"G": 0.0}, supply=hot)) < 1e-9
    assert abs(log_ratio(sim, {"G": 0.0})) < 1e-9


def test_no_gates_gives_the_plain_simulator():
    assert type(make_simulator(net(PARALLEL), CFG, gates=[], env_nodes=ENV)) is LogLinearSimulator
    assert isinstance(make_simulator(net(PARALLEL), CFG, gates=[gate(node="G")], env_nodes=ENV), GatedSimulator)
    hill = ODEConfig(K=1.0, n=1, model="hill")
    assert not isinstance(make_simulator(net(PARALLEL), hill, gates=[gate(node="G")], env_nodes=ENV), GatedSimulator)
