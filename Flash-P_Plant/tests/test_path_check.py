"""path_check.py — two marks on a test whose phenotype changed that no K and n can fit: no path
in the observed direction, and a knockout of some members of a composite that changed the
phenotype (the members are not redundant).

Motivation: analysis/misfit_mechanics — in the _8 and tomato _10 baselines, 5 wrong-direction
misfits had no path in the observed direction and refinement left them; 3 rice misfits were
single knockouts of a composite member, encoded 0.997.
"""
import json

import builder_tests as bt
import path_check as pc

EDGES = [{"s": "CKX9", "t": "Cytokinin", "x": -1, "eid": "E1"},
         {"s": "Cytokinin", "t": "TB1", "x": -1, "eid": "E2"},
         {"s": "TB1", "t": "Tiller_Number", "x": -1, "eid": "E3"},
         {"s": "D53", "t": "TB1", "x": 1, "eid": "E4"},
         {"s": "D53", "t": "MOC1", "x": -1, "eid": "E5"},
         {"s": "MOC1", "t": "Tiller_Number", "x": 1, "eid": "E6"},
         {"s": "HBP", "t": "MOC1", "x": 1, "eid": "E7"}]


def test_a_path_is_read_as_the_direction_it_implies():
    g = pc.signed_graph(EDGES)
    # CKX9 oe: -1 * -1 * -1 = down; observed up has no path
    state, path = pc.observed_direction_path(g, {"CKX9": 1}, "Tiller_Number", 1)
    assert state == "opposite only"
    assert pc.format_path(path) == "CKX9 -| Cytokinin -| TB1 -| Tiller_Number (E1, E2, E3)"
    # a knockout reverses it: ckx9 ko implies up
    assert pc.observed_direction_path(g, {"CKX9": -1}, "Tiller_Number", 1)[0] == "supported"
    # both D53 paths (via TB1, via MOC1) are negative: a d53 knockout can only raise the phenotype
    assert pc.observed_direction_path(g, {"D53": -1}, "Tiller_Number", 1)[0] == "supported"
    assert pc.observed_direction_path(g, {"D53": -1}, "Tiller_Number", -1)[0] == "opposite only"
    assert pc.observed_direction_path(g, {"Ghost": 1}, "Tiller_Number", 1)[0] == "no path"


def test_inputs_are_what_the_test_changes_against_its_baseline():
    assert pc.perturbed_inputs(({}, {}), ({"A": 0.0, "B": 2.0}, {"S": 1.0})) == {"A": -1, "B": 1, "S": 1}
    # a condition baseline that shares the supplied node and the condition modifier
    assert pc.perturbed_inputs(({"Photoperiod": 0.5}, {"S": 1.0}), ({"Photoperiod": 0.5, "A": 0.0}, {"S": 1.0})) == {"A": -1}


def test_a_composite_member_knockout_that_changed_the_phenotype_is_marked():
    g = pc.signed_graph(EDGES)
    ms = pc.marks(g, {"HBP"}, "Tiller_Number", -1, ({}, {}), ({"HBP": 0.997}, {}))
    assert ms == ["composite HBP not redundant: a knockout of some of its members changed the phenotype "
                  "(BUILDER_AGENT.md §9.2)"]
    # all members knocked out (0.0) is no mark; nor is the same modifier already in the baseline
    assert pc.marks(g, {"HBP"}, "Tiller_Number", -1, ({}, {}), ({"HBP": 0.0}, {})) == []
    assert [m[:7] for m in pc.marks(g, {"HBP"}, "Tiller_Number", 1, ({"HBP": 0.997}, {}),
                                    ({"HBP": 0.997, "D53": 2.0}, {}))] == ["no path"]


def _net(tmp_path):
    net = tmp_path / "NET"
    (net / "data").mkdir(parents=True)
    (net / "network").mkdir()
    nodes = [{"id": n, "ty": "G"} for n in ("CKX9", "TB1", "D53", "MOC1")] + \
            [{"id": "Cytokinin", "ty": "H"}, {"id": "Tiller_Number", "ty": "P"},
             {"id": "HBP", "ty": "G", "mb": ["HBP1", "HBP2"]}]
    (net / "network" / "network.json").write_text(json.dumps({"metadata": {}, "nodes": nodes, "edges": EDGES}))
    tests = [{"id": "T001", "g": "CKX9", "pt": "overexpression", "ed": "up", "sp": "x", "d": "x"},
             {"id": "T002", "g": "CKX9", "pt": "knockout", "ed": "up", "sp": "x", "d": "x"},
             {"id": "T003", "g": "HBP1", "pt": "knockout", "ed": "dn", "sp": "x", "d": "x"},
             {"id": "T004", "g": "HBP1", "pt": "knockout", "ed": "nc", "sp": "x", "d": "x"}]
    return net, tests


def test_builder_tests_marks_the_shown_tests(tmp_path):
    net, tests = _net(tmp_path)
    ms = bt.structural_marks(str(net), tests)
    assert set(ms) == {"T001", "T003"}                 # T002 fits; T004 observed no change
    assert ms["T001"][0].startswith("no path in the observed direction (up): shortest opposite CKX9 -| Cytokinin")
    assert ms["T003"][0].startswith("composite HBP not redundant")


def test_script_marks_every_step3_test_of_the_model(tmp_path, capsys):
    net, _ = _net(tmp_path)
    eqs = {"metadata": {}, "parameters": {}, "equations": [
        {"n": "CKX9", "ty": "G", "src": True, "a": [], "inh": [], "f": "x"},
        {"n": "D53", "ty": "G", "src": True, "a": [], "inh": [], "f": "x"},
        {"n": "HBP", "ty": "G", "src": True, "a": [], "inh": [], "f": "x"},
        {"n": "Cytokinin", "ty": "H", "src": False, "a": [], "inh": ["CKX9"], "f": "x"},
        {"n": "TB1", "ty": "G", "src": False, "a": ["D53"], "inh": ["Cytokinin"], "f": "x"},
        {"n": "MOC1", "ty": "G", "src": False, "a": ["HBP"], "inh": ["D53"], "f": "x"},
        {"n": "Tiller_Number", "ty": "P", "src": False, "a": ["MOC1"], "inh": ["TB1"], "f": "x"}]}
    (net / "network" / "algebraic_equations.json").write_text(json.dumps(eqs))
    (net / "data" / "reconciled_perturbation_dataset.json").write_text(json.dumps({
        "metadata": {"phenotype_node": "Tiller_Number"}, "perturbations": [
            {"id": "T001", "g": "CKX9", "pt": "overexpression", "ed": "up", "ng": ["CKX9"], "m": {"CKX9": 2.0},
             "exo": {}, "cb": "WT", "rt": "d", "d": "10.1111/a"},
            {"id": "T003", "g": "HBP1", "pt": "knockout", "ed": "dn", "ng": ["HBP"], "m": {"HBP": 0.997},
             "exo": {}, "cb": "WT", "rt": "cm", "d": "10.1111/a"}]}))
    assert pc.main([str(net)]) == 0
    out = capsys.readouterr().out
    assert "T001 | CKX9 | no path in the observed direction (up)" in out
    assert "T003 | HBP1 | composite HBP not redundant" in out
    assert "baseline: 2 tests whose phenotype changed carry a mark" in out


def test_a_no_path_mark_names_an_available_curated_path_in_the_observed_direction():
    """The curated edges hold CKX9 -| Cytokinin -| SPL -> Tiller_Number, which the network left
    out: a ckx9 overexpression observed up has a route after all. A gap edge, an ungrounded edge
    between concrete nodes, or a route much longer than the opposite one is never offered."""
    g = pc.signed_graph(EDGES)
    cur = {"metadata": {"phenotype_node": "Tiller_Number"},
           "nodes": {"CKX9": "G", "Cytokinin": "H", "TB1": "G", "SPL": "G", "X1": "G", "X2": "G", "X3": "G",
                     "Tiller_Number": "P"},
           "edges": EDGES + [{"eid": "E8", "s": "Cytokinin", "t": "SPL", "x": -1},
                             {"eid": "E9", "s": "SPL", "t": "Tiller_Number", "x": 1}]}
    ms = pc.marks(g, set(), "Tiller_Number", 1, ({}, {}), ({"CKX9": 2.0}, {}), pc.curated_graph(cur))
    assert ms[0].endswith("; available: CKX9 -| Cytokinin -| SPL -> Tiller_Number (E1, E8, E9)")
    for blocked in ({"eid": "E8", "s": "Cytokinin", "t": "SPL", "x": -1, "v": "q"},
                    {"eid": "E8", "s": "Cytokinin", "t": "SPL", "x": -1, "gap": True}):
        cur2 = {**cur, "edges": EDGES + [blocked, {"eid": "E9", "s": "SPL", "t": "Tiller_Number", "x": 1}]}
        assert "available" not in pc.marks(g, set(), "Tiller_Number", 1, ({}, {}), ({"CKX9": 2.0}, {}),
                                           pc.curated_graph(cur2))[0]
    long = {**cur, "edges": EDGES + [{"eid": "E8", "s": "Cytokinin", "t": "X1", "x": 1},
                                     {"eid": "E9", "s": "X1", "t": "X2", "x": 1},
                                     {"eid": "E10", "s": "X2", "t": "SPL", "x": 1},
                                     {"eid": "E11", "s": "SPL", "t": "X3", "x": 1},
                                     {"eid": "E12", "s": "X3", "t": "Tiller_Number", "x": -1}]}
    # opposite path 3 edges; this one 6 (> 3 + EXTRA_EDGES)
    assert "available" not in pc.marks(g, set(), "Tiller_Number", 1, ({}, {}), ({"CKX9": 2.0}, {}),
                                       pc.curated_graph(long))[0]


def test_a_composite_searches_from_its_members_curated_names():
    g = pc.signed_graph([{"s": "HBP", "t": "Tiller_Number", "x": 1, "eid": "E7"}])
    cur = {"metadata": {}, "nodes": {"HBP1": "G", "Tiller_Number": "P"},
           "edges": [{"eid": "E20", "s": "HBP1", "t": "Tiller_Number", "x": -1}]}
    ms = pc.marks(g, {"HBP"}, "Tiller_Number", -1, ({}, {}), ({"HBP": 2.0}, {}), pc.curated_graph(cur),
                  {"HBP": ["HBP1", "HBP2"]})
    assert ms[0].endswith("; available: HBP1 -| Tiller_Number (E20)")
