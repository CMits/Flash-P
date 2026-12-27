"""A tested gene counts as linked only when a usable path of curated edges leads from it to the
phenotype: linking_check.py lists a dead end (``no path onward from X``) for the Step 1 linking
workers to search, and builder_tests.py labels it ``no usable path onward from X``.

Motivation: analysis/runs_10 (_8 vs _14) — 10-27 tests per run were on genes Step 1 called
linked whose edges ended at a node with no usable edge onward (tomato RBOHF/ETO1 -> ROS, tiller
LBO, WRKY53, SPL4); the BUILDER left them out, correctly, and their tests were never scored.
"""
import json

import builder_tests as bt
import linking_check as lc

META = {"phenotype_node": "Leaf_Na"}
NODES = {"RBOHF": "G", "ROS": "M", "SOS1": "G", "HKT1": "G", "NHX2": "G", "Xylem_Na": "PROCESS",
         "Salinity": "E", "Leaf_Na": "P"}
EDGES = [{"eid": "E001", "s": "RBOHF", "t": "ROS", "x": 1, "d": "10.1/a"},
         {"eid": "E002", "s": "SOS1", "t": "Xylem_Na", "x": -1, "d": "10.1/b"},
         {"eid": "E003", "s": "Xylem_Na", "t": "Leaf_Na", "x": 1, "d": "10.1/b", "v": "q"},   # PROCESS end: usable
         {"eid": "E004", "s": "HKT1", "t": "Xylem_Na", "x": -1, "d": "10.1/c"},
         {"eid": "E005", "s": "SOS1", "t": "NHX2", "x": 1, "d": "10.1/d"},                    # NHX2: nothing out
         {"eid": "E006", "s": "Salinity", "t": "ROS", "x": 1, "d": "10.1/e"}]
TESTS = [{"id": "T001", "g": "RBOHF", "pt": "knockout", "ed": "up", "sp": "x", "d": "10.1/a", "qt": "x"},
         {"id": "T002", "g": "SOS1", "pt": "knockout", "ed": "up", "sp": "x", "d": "10.1/b", "qt": "x"},
         {"id": "T003", "g": "NHX2", "pt": "overexpression", "ed": "dn", "sp": "x", "d": "10.1/d", "qt": "x"}]


def _net(tmp_path, edges, log=()):
    d = tmp_path / "NET" / "data"
    d.mkdir(parents=True)
    (d / "curated_edges.json").write_text(json.dumps({"metadata": META, "nodes": NODES, "edges": edges}))
    (d / "perturbation_dataset.json").write_text(json.dumps({"metadata": META, "perturbations": TESTS}))
    (d / "holdout.json").write_text(json.dumps({"held_out": []}))
    (d / "lit_search_log.jsonl").write_text("".join(json.dumps({"query": q}) + "\n" for q in log))
    return d.parent


def test_usable_graph_drops_gap_edges_and_ungrounded_edges_between_concrete_nodes():
    cur = {"metadata": META, "nodes": NODES, "edges": EDGES + [
        {"eid": "E007", "s": "ROS", "t": "SOS1", "x": -1, "d": "10.1/f", "v": "q"},     # M -> G ungrounded
        {"eid": "E008", "s": "ROS", "t": "HKT1", "x": -1, "gap": True}]}
    g = lc.usable_graph(cur)
    assert "ROS" not in g and g["Xylem_Na"] == {"Leaf_Na"}
    reach = lc.reaching(g, "Leaf_Na")
    assert {"SOS1", "HKT1", "Xylem_Na", "Leaf_Na"} <= reach and "RBOHF" not in reach and "NHX2" not in reach
    assert lc.dead_ends(g, ["RBOHF"]) == ["ROS"]
    assert lc.dead_ends(g, ["NHX2"]) == ["NHX2"]


def test_linking_check_lists_a_dead_end_and_searches_for_it(tmp_path, capsys):
    net = _net(tmp_path, EDGES, log=["TITLE_ABS:(RBOHF) AND TITLE_ABS:(salt)"])
    assert lc.main([str(net)]) == 1
    out = capsys.readouterr().out
    assert "RBOHF (T001): no path onward from ROS — searched: no" in out    # RBOHF named, ROS not
    assert "NHX2 (T003): no path onward from NHX2 — searched: no" in out
    assert "SOS1" not in out
    (net / "data" / "lit_search_log.jsonl").write_text(
        json.dumps({"query": "TITLE_ABS:(ROS) AND TITLE_ABS:(sodium)", "tag": "linking"}) + "\n"
        + json.dumps({"query": "TITLE_ABS:(NHX2) AND TITLE_ABS:(sodium)", "tag": "linking"}) + "\n")
    assert lc.main([str(net)]) == 0
    assert "not yet searched: 0" in capsys.readouterr().out
    # an onward edge found by the worker links RBOHF
    net2 = _net(tmp_path / "b", EDGES + [{"eid": "E007", "s": "ROS", "t": "SOS1", "x": 1, "d": "10.1/f"}])
    lc.main([str(net2)])
    assert "RBOHF" not in capsys.readouterr().out


def test_builder_table_labels_a_dead_end_after_step_1_6(tmp_path, capsys):
    # ROS -> SOS1 exists but Step 1.6 found it ungrounded: the structure check would block it
    net = _net(tmp_path, EDGES + [{"eid": "E007", "s": "ROS", "t": "SOS1", "x": 1, "d": "10.1/f", "v": "q"}])
    bt.main([str(net)])
    out = capsys.readouterr().out
    assert "[RBOHF: no usable path onward from ROS]" in out
    assert "[NHX2: no usable path onward from NHX2]" in out
    assert "[SOS1: linked]" in out
