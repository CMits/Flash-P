"""Propagation variants of the ODE validator (branch trim3-ode-variants): the defaults are the
v1.0 model; combine="mean", ko_level and model="loglinear" change only what they say."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Agent" / "shared"))

from ode_validator import ODEConfig, ODESimulator, LogLinearSimulator, make_simulator  # noqa: E402
from validation_common import AlgebraicNetwork, Equation  # noqa: E402


def net(equations):
    eqs = {node: Equation(node=node, node_type="G", activators=acts, inhibitors=inhs)
           for node, (acts, inhs) in equations.items()}
    return AlgebraicNetwork(metadata={}, equations=eqs, phenotype_node="P")


# A and B both activate C; C activates P; D inhibits P
FAN_IN = {"A": ([], []), "B": ([], []), "D": ([], []), "C": (["A", "B"], []), "P": (["C"], ["D"])}


def trait(sim, mods):
    return sim.simulate(mods, {})[0]["P"] / sim.get_wt_baseline()["P"]


def test_the_reported_propagation_is_loglinear_and_hill_stays_v1():
    cfg = ODEConfig()
    assert (cfg.model, cfg.combine, cfg.ko_level, cfg.ko_clamp) == ("loglinear", "and", 0.0, True)
    assert isinstance(make_simulator(net(FAN_IN), cfg), LogLinearSimulator)
    assert isinstance(make_simulator(net(FAN_IN), ODEConfig(model="hill")), ODESimulator)


def test_and_knockout_of_one_activator_switches_the_node_off():
    sim = ODESimulator(net(FAN_IN), ODEConfig(model="hill"))
    assert trait(sim, {"A": 0.0}) < 0.01


def test_mean_knockout_of_one_activator_removes_only_its_share():
    sim = ODESimulator(net(FAN_IN), ODEConfig(model="hill", combine="mean"))
    assert 0.2 < trait(sim, {"A": 0.0}) < 0.9


def test_leaky_knockout_keeps_some_signal():
    hard = trait(ODESimulator(net(FAN_IN), ODEConfig(model="hill")), {"A": 0.0})
    leaky = trait(ODESimulator(net(FAN_IN), ODEConfig(model="hill", ko_level=0.2)), {"A": 0.0})
    assert leaky > hard and leaky < 1.0


def test_and_masking_is_gone_in_loglinear():
    # Upstream overexpression on top of a knockout of the other required activator:
    # the Hill AND model cannot move P (masked); the log-linear response adds the two changes
    and_sim = ODESimulator(net(FAN_IN), ODEConfig(model="hill"))
    masked = and_sim.simulate({"A": 0.0, "B": 2.0}, {})[0]["P"] / and_sim.simulate({"A": 0.0}, {})[0]["P"]
    assert abs(masked - 1) < 0.01
    lin = LogLinearSimulator(net(FAN_IN), ODEConfig(model="loglinear"))
    added = lin.simulate({"A": 0.0, "B": 2.0}, {})[0]["P"] / lin.simulate({"A": 0.0}, {})[0]["P"]
    assert added > 1.01


def test_loglinear_matches_hill_for_a_small_change():
    for combine in ("and", "mean"):
        cfg = ODEConfig(model="hill", combine=combine, K=1.0, n=2)
        hill = trait(ODESimulator(net(FAN_IN), cfg), {"A": 1.05, "D": 0.97})
        lin = trait(LogLinearSimulator(net(FAN_IN), ODEConfig(model="loglinear", combine=combine)), {"A": 1.05, "D": 0.97})
        assert abs(math.log(hill) - math.log(lin)) < 0.01


def test_loglinear_wild_type_is_one_and_signs_follow_edges():
    lin = LogLinearSimulator(net(FAN_IN), ODEConfig(model="loglinear"))
    assert all(abs(v - 1.0) < 1e-9 for v in lin.get_wt_baseline().values())
    assert trait(lin, {"A": 2.0}) > 1.0
    assert trait(lin, {"D": 2.0}) < 1.0
    assert trait(lin, {"D": 0.0}) > 1.0


def test_builder_tests_predicts_with_the_reported_propagation():
    # the BUILDER fits to what builder_tests.py predicts: it must use the same model as the validator
    src = (Path(__file__).resolve().parent.parent / "Agent" / "shared" / "builder_tests.py").read_text()
    assert "make_simulator(" in src and "ODESimulator(" not in src


# ko_clamp (v1.1, on by default): a knocked-out node no longer responds to its regulators
# X activates Y and W; Y activates P; W activates P (a route around Y); Z inhibits Y
CLAMP = {"X": ([], []), "Z": ([], []), "Y": (["X"], ["Z"]), "W": (["X"], []), "P": (["Y", "W"], [])}


def ratio(sim, test, comparison):
    return sim.simulate(test, {})[0]["P"] / sim.simulate(comparison, {})[0]["P"]


def test_clamp_gives_exact_epistasis_through_the_knocked_out_node():
    only_via_y = {"X": ([], []), "Y": (["X"], []), "P": (["Y"], [])}
    plain = LogLinearSimulator(net(only_via_y), ODEConfig(ko_clamp=False))
    clamp = LogLinearSimulator(net(only_via_y), ODEConfig(ko_clamp=True))
    assert ratio(plain, {"X": 2.0, "Y": 0.0}, {"Y": 0.0}) > 1.01     # unclamped: X still moves P
    assert abs(ratio(clamp, {"X": 2.0, "Y": 0.0}, {"Y": 0.0}) - 1) < 1e-9


def test_clamp_keeps_routes_around_the_knocked_out_node():
    full = LogLinearSimulator(net(CLAMP), ODEConfig(ko_clamp=False))
    clamp = LogLinearSimulator(net(CLAMP), ODEConfig(ko_clamp=True))
    r_full = ratio(full, {"X": 2.0, "Y": 0.0}, {"Y": 0.0})
    r_clamp = ratio(clamp, {"X": 2.0, "Y": 0.0}, {"Y": 0.0})
    assert 1.01 < r_clamp < r_full                                     # only the W route is left


def test_clamp_matches_a_network_without_the_knocked_out_nodes_inputs():
    cut = dict(CLAMP, Y=([], []))
    clamp = LogLinearSimulator(net(CLAMP), ODEConfig(ko_clamp=True, K=2.0, n=2))
    direct = LogLinearSimulator(net(cut), ODEConfig(K=2.0, n=2, ko_clamp=False))
    for test in ({"Y": 0.0}, {"X": 2.0, "Y": 0.0}, {"Z": 0.0, "Y": 0.0}, {"X": 0.5, "Z": 2.0, "Y": 0.0}):
        a, b = clamp.simulate(test, {})[0], direct.simulate(test, {})[0]
        assert all(abs(a[k] - b[k]) < 1e-9 * max(1.0, abs(b[k])) for k in b)


def test_clamp_changes_nothing_without_a_knockout():
    plain = LogLinearSimulator(net(CLAMP), ODEConfig(ko_clamp=False))
    clamp = LogLinearSimulator(net(CLAMP), ODEConfig(ko_clamp=True))
    for test in ({}, {"X": 2.0}, {"Y": 0.5, "Z": 2.0}):
        assert plain.simulate(test, {})[0] == clamp.simulate(test, {})[0]
