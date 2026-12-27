"""loop_gain.py: positive feedback loops that the log-linear ODE cannot solve."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Agent" / "shared"))
import loop_gain  # noqa: E402


def eqs(spec):
    """{node: (activators, inhibitors)} -> equations as validation_common gives them."""
    return {k: SimpleNamespace(activators=list(a), inhibitors=list(i)) for k, (a, i) in spec.items()}


MUTUAL_INHIBITION = eqs({"Signal": ([], []), "A": (["Signal"], ["B"]), "B": ([], ["A"]),
                         "Trait": (["B"], [])})
VERNALIZATION = eqs({"Vern": ([], []), "VRN1": (["Vern", "FT1"], []), "VRN2": ([], ["VRN1"]),
                     "FT1": ([], ["VRN2"]), "DTH": ([], ["FT1"])})
NEGATIVE = eqs({"Na": (["Stress"], ["SOS1"]), "Stress": ([], []), "SOS3": (["Na"], []),
                "SOS2": (["SOS3"], []), "SOS1": (["SOS2"], []), "Trait": ([], ["Na"])})


def test_slopes_at_the_defaults_are_one():
    assert loop_gain.slopes(1.0, 2) == (1.0, 1.0)


def test_mutual_inhibition_is_one_positive_loop():
    loops = loop_gain.simple_loops(loop_gain.signed_edges(MUTUAL_INHIBITION))
    assert len(loops) == 1 and loops[0]["positive"] and loops[0]["inhibitions"] == 2


def test_mutual_inhibition_is_singular_at_the_defaults():
    r = loop_gain.check(MUTUAL_INHIBITION, 1.0, 2)
    assert r["invalid"] and abs(r["largest_real_eigenvalue"] - 1.0) < 1e-3
    assert r["loop_nodes"] == ["A", "B"]


def test_mutual_inhibition_is_reversed_where_its_gain_exceeds_one():
    # K = 0.5, n = 2: b = 1.6, loop gain b^2 = 2.56, eigenvalue 1.6
    r = loop_gain.check(MUTUAL_INHIBITION, 0.5, 2)
    assert r["invalid"] and abs(r["largest_real_eigenvalue"] - 1.6) < 1e-2


def test_mutual_inhibition_is_solvable_where_its_gain_is_below_one():
    assert not loop_gain.check(MUTUAL_INHIBITION, 5.0, 1)["invalid"]      # b = 1/6


def test_the_vernalization_instance_is_singular_at_the_defaults():
    assert loop_gain.check(VERNALIZATION, 1.0, 2)["invalid"]


def test_a_negative_loop_is_always_solvable():
    edges = loop_gain.signed_edges(NEGATIVE)
    assert [l["positive"] for l in loop_gain.simple_loops(edges)] == [False]
    for K in (0.1, 0.5, 1.0, 2.0, 5.0, 10.0):
        for n in (1, 2, 3, 4):
            assert not loop_gain.check(NEGATIVE, K, n)["invalid"], (K, n)


def test_a_self_inhibition_is_solvable_and_a_self_activation_is_not():
    self_inh = eqs({"S": ([], []), "D14": (["S"], ["D14"]), "T": (["D14"], [])})
    self_act = eqs({"S": ([], []), "X": (["S", "X"], []), "T": (["X"], [])})
    assert not loop_gain.check(self_inh, 1.0, 2)["invalid"]
    assert loop_gain.check(self_act, 1.0, 2)["invalid"]


def test_a_regulator_without_an_equation_is_not_in_the_solve():
    e = eqs({"A": (["Missing"], ["B"]), "B": ([], ["A"])})
    assert all(s in e and t in e for s, t, _ in loop_gain.signed_edges(e))


def test_mean_combine_divides_the_activator_share():
    # positive loop A -> B -> A, each with a second activator: shares 1/2 each, gain 1/4
    e = eqs({"S": ([], []), "A": (["S", "B"], []), "B": (["S", "A"], [])})
    assert loop_gain.check(e, 1.0, 2)["invalid"]
    assert not loop_gain.check(e, 1.0, 2, combine="mean")["invalid"]
