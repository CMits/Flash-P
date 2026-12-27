"""Structure check 9 (user decision 2026-10-08, option 2): a molecular node (gene, protein
complex, regulatory RNA, hormone, metabolite) that reaches the PHENOTYPE node through other nodes
with the same sign carries no direct edge to it as well. The BUILDER removes such an edge; the
check blocks on the baseline and only reports on refinement iterations (refinement's direct
edges stay, user decision 2026-10-08). A direct edge whose only other route has the opposite
sign is kept and reported as a wiring conflict."""
import json
from pathlib import Path

import check_network_structure as cns


def _n(i, ty="G"):
    return {"id": i, "type": {"G": "GENE", "P": "PHENOTYPE", "PR": "PROCESS", "H": "HORMONE"}[ty]}


def _e(s, t, x=1, eid=None):
    return {"source": s, "target": t, "sign": x, "edge_id": eid or f"{s}>{t}"}


def _check(nodes, edges, blocking=True):
    return cns.check_direct_phenotype_edges(nodes, edges, "Ph", blocking=blocking)


def test_same_sign_route_makes_the_direct_edge_redundant():
    nodes = [_n("A"), _n("B"), _n("Ph", "P")]
    c = _check(nodes, [_e("A", "B"), _e("B", "Ph"), _e("A", "Ph")])
    assert not c["passed"]
    assert [(r["source"], r["route"]) for r in c["redundant"]] == [("A", ["A", "B", "Ph"])]


def test_inhibition_twice_is_the_same_sign():
    nodes = [_n("A"), _n("B"), _n("Ph", "P")]
    c = _check(nodes, [_e("A", "B", -1), _e("B", "Ph", -1), _e("A", "Ph", 1)])
    assert [r["source"] for r in c["redundant"]] == ["A"]


def test_opposite_sign_route_keeps_the_edge_and_reports_a_conflict():
    nodes = [_n("A"), _n("B"), _n("Ph", "P")]
    c = _check(nodes, [_e("A", "B", -1), _e("B", "Ph", 1), _e("A", "Ph", 1)])
    assert c["passed"] and c["redundant"] == []
    assert [r["source"] for r in c["opposite_sign"]] == ["A"]


def test_a_node_with_only_its_direct_edge_passes():
    c = _check([_n("A"), _n("Ph", "P")], [_e("A", "Ph")])
    assert c["passed"] and c["redundant"] == [] and c["opposite_sign"] == []


def test_process_nodes_keep_their_direct_edges():
    nodes = [_n("Cell_Division", "PR"), _n("Cell_Expansion", "PR"), _n("Ph", "P")]
    c = _check(nodes, [_e("Cell_Division", "Cell_Expansion"), _e("Cell_Expansion", "Ph"),
                       _e("Cell_Division", "Ph")])
    assert c["passed"] and c["redundant"] == []


def test_hormones_count_as_molecular():
    nodes = [_n("BR", "H"), _n("BZR1"), _n("Ph", "P")]
    c = _check(nodes, [_e("BR", "BZR1"), _e("BZR1", "Ph"), _e("BR", "Ph")])
    assert [r["source"] for r in c["redundant"]] == ["BR"]


def test_a_route_may_pass_through_other_direct_inputs_and_loops_end():
    nodes = [_n("A"), _n("B"), _n("C"), _n("Ph", "P")]
    edges = [_e("A", "B"), _e("B", "C"), _e("C", "B", -1), _e("C", "Ph"), _e("B", "Ph"), _e("A", "Ph")]
    c = _check(nodes, edges)
    assert {r["source"] for r in c["redundant"]} == {"A", "B"}


def test_on_a_refinement_iteration_it_only_reports():
    nodes = [_n("A"), _n("B"), _n("Ph", "P")]
    c = _check(nodes, [_e("A", "B"), _e("B", "Ph"), _e("A", "Ph")], blocking=False)
    assert c["passed"] and [r["source"] for r in c["redundant"]] == ["A"]


def test_audit_blocks_on_the_baseline(tmp_path):
    net = tmp_path / "Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    nodes = [{"id": "A", "ty": "G", "src": True}, {"id": "B", "ty": "G", "src": False},
             {"id": "Ph", "ty": "P", "src": False}]
    edges = [{"s": "A", "t": "B", "x": 1, "d": "10.1111/a"}, {"s": "B", "t": "Ph", "x": 1, "d": "10.1111/b"},
             {"s": "A", "t": "Ph", "x": 1, "d": "10.1111/c"}]
    (net / "network" / "network.json").write_text(json.dumps(
        {"metadata": {"phenotype_node": "Ph"}, "nodes": nodes, "edges": edges}))
    report = cns.audit_network(net / "network" / "network.json")
    assert "check_9_direct_edges" in cns.CHECK_KEYS
    c9 = report["check_9_direct_edges"]
    assert not c9["passed"] and [r["source"] for r in c9["redundant"]] == ["A"]
    assert "[9/9]" in cns.render_report(report)


def test_instructions_state_nine_checks_and_the_builder_rule():
    root = Path(__file__).resolve().parent.parent
    for rel in ("CLAUDE.md", "Agent/BUILDER_AGENT.md", "Agent/REFINEMENT_AGENT.md"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "9 checks" in text and "8 checks" not in text, rel
    ref = (root / "Agent/shared/PIPELINE_REFERENCE.md").read_text(encoding="utf-8")
    assert "runs 9 checks on the reported model" in ref and "(9) a molecular node" in ref
    builder = (root / "Agent/BUILDER_AGENT.md").read_text(encoding="utf-8")
    assert "check 9" in builder and "no direct edge to the PHENOTYPE node as well" in builder


# --- Process nodes (Option B, 2026-10-10): opposite-sign routes into a PROCESS node are reported, never blocking.

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "check9_golden.json"


def _check_section(text):
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith("[9/"))
    end = next(i for i in range(start, len(lines)) if lines[i] == "")
    return "\n".join(lines[start:end])


def test_opposite_sign_route_into_a_process_node_is_reported_not_blocking():
    # IPA1 -> D53 -> Bud_Outgrowth beside IPA1 -| Bud_Outgrowth (the Option C tillering case)
    nodes = [_n("IPA1"), _n("D53"), _n("Bud_Outgrowth", "PR"), _n("Ph", "P")]
    edges = [_e("IPA1", "D53"), _e("D53", "Bud_Outgrowth"), _e("IPA1", "Bud_Outgrowth", -1),
             _e("Bud_Outgrowth", "Ph")]
    c = _check(nodes, edges)
    assert c["passed"] and c["redundant"] == [] and c["opposite_sign"] == []
    assert [(r["source"], r["target"], r["sign"], r["route"]) for r in c["process_conflicts"]] == [
        ("IPA1", "Bud_Outgrowth", -1, ["IPA1", "D53", "Bud_Outgrowth"])]


def test_same_sign_route_into_a_process_node_gives_no_row():
    # SGR -> Chlorophyll_Degradation beside SGR -> NYC1 -> Chlorophyll_Degradation: the direct edge is the detail kept
    nodes = [_n("SGR"), _n("NYC1"), _n("Chlorophyll_Degradation", "PR"), _n("Ph", "P")]
    edges = [_e("SGR", "NYC1"), _e("NYC1", "Chlorophyll_Degradation"), _e("SGR", "Chlorophyll_Degradation"),
             _e("Chlorophyll_Degradation", "Ph", -1)]
    c = _check(nodes, edges)
    assert c["passed"] and c["redundant"] == [] and c["process_conflicts"] == []


def test_a_same_sign_route_beside_an_opposite_one_is_not_a_conflict():
    nodes = [_n("A"), _n("B"), _n("C"), _n("Cell_Proliferation", "PR"), _n("Ph", "P")]
    edges = [_e("A", "Cell_Proliferation"), _e("A", "B"), _e("B", "Cell_Proliferation"),
             _e("A", "C"), _e("C", "Cell_Proliferation", -1), _e("Cell_Proliferation", "Ph")]
    assert _check(nodes, edges)["process_conflicts"] == []


def test_process_to_process_edges_are_not_checked():
    nodes = [_n("Cell_Division", "PR"), _n("X", "PR"), _n("Cell_Expansion", "PR"), _n("Ph", "P")]
    edges = [_e("Cell_Division", "X", -1), _e("X", "Cell_Expansion"), _e("Cell_Division", "Cell_Expansion"),
             _e("Cell_Expansion", "Ph")]
    c = _check(nodes, edges)
    assert c["process_conflicts"] == [] and c["redundant"] == []


def test_a_loop_through_a_process_node_ends():
    nodes = [_n("A"), _n("B"), _n("Cell_Proliferation", "PR"), _n("Ph", "P")]
    edges = [_e("A", "Cell_Proliferation"), _e("A", "B"), _e("B", "A", -1), _e("Cell_Proliferation", "B"),
             _e("B", "Ph")]
    c = _check(nodes, edges)
    assert c["passed"] and c["process_conflicts"] == []


def test_a_dead_end_process_node_is_still_checked():
    nodes = [_n("A"), _n("B"), _n("Bud_Outgrowth", "PR"), _n("Ph", "P")]
    edges = [_e("A", "B", -1), _e("B", "Bud_Outgrowth"), _e("A", "Bud_Outgrowth"), _e("A", "Ph")]
    c = _check(nodes, edges)
    assert [(r["source"], r["target"]) for r in c["process_conflicts"]] == [("A", "Bud_Outgrowth")]


def test_on_a_refinement_iteration_process_conflicts_are_reported_the_same():
    nodes = [_n("IPA1"), _n("D53"), _n("Bud_Outgrowth", "PR"), _n("Ph", "P")]
    edges = [_e("IPA1", "D53"), _e("D53", "Bud_Outgrowth"), _e("IPA1", "Bud_Outgrowth", -1),
             _e("Bud_Outgrowth", "Ph")]
    c = _check(nodes, edges, blocking=False)
    assert c["passed"] and [r["source"] for r in c["process_conflicts"]] == ["IPA1"]


def test_report_names_the_process_node_and_reads_the_short_type_code(tmp_path):
    net = tmp_path / "Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    nodes = [{"id": "IPA1", "ty": "G", "src": True}, {"id": "D53", "ty": "G", "src": False},
             {"id": "Bud_Outgrowth", "ty": "PR", "src": False}, {"id": "Ph", "ty": "P", "src": False}]
    edges = [{"s": "IPA1", "t": "D53", "x": 1, "d": "10.1111/a"},
             {"s": "D53", "t": "Bud_Outgrowth", "x": 1, "d": "10.1111/b"},
             {"s": "IPA1", "t": "Bud_Outgrowth", "x": -1, "d": "10.1111/c"},
             {"s": "Bud_Outgrowth", "t": "Ph", "x": 1, "d": "10.1111/d"}]
    (net / "network" / "network.json").write_text(json.dumps(
        {"metadata": {"phenotype_node": "Ph"}, "nodes": nodes, "edges": edges}))
    report = cns.audit_network(net / "network" / "network.json")
    assert report["check_9_direct_edges"]["passed"]
    text = _check_section(cns.render_report(report))
    assert "1 direct edge(s) into a PROCESS node whose other routes into it all have the opposite sign" in text
    assert "    - IPA1 -> Bud_Outgrowth (-), opposite via IPA1 -> D53 -> Bud_Outgrowth" in text


def test_report_truncates_more_than_twenty_process_conflicts(tmp_path):
    net = tmp_path / "Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    nodes = [{"id": "Bud_Outgrowth", "ty": "PR", "src": False}, {"id": "Ph", "ty": "P", "src": False}]
    edges = [{"s": "Bud_Outgrowth", "t": "Ph", "x": 1, "d": "10.1111/z"}]
    for i in range(23):
        nodes += [{"id": f"G{i}", "ty": "G", "src": True}, {"id": f"M{i}", "ty": "G", "src": False}]
        edges += [{"s": f"G{i}", "t": f"M{i}", "x": 1, "d": f"10.1111/a{i}"},
                  {"s": f"M{i}", "t": "Bud_Outgrowth", "x": 1, "d": f"10.1111/b{i}"},
                  {"s": f"G{i}", "t": "Bud_Outgrowth", "x": -1, "d": f"10.1111/c{i}"}]
    (net / "network" / "network.json").write_text(json.dumps(
        {"metadata": {"phenotype_node": "Ph"}, "nodes": nodes, "edges": edges}))
    text = _check_section(cns.render_report(cns.audit_network(net / "network" / "network.json")))
    assert "23 direct edge(s) into a PROCESS node" in text
    assert sum(1 for l in text.splitlines() if l.startswith("    - G")) == 20
    assert "    ... and 3 more" in text


def test_fixtures_with_process_nodes_but_no_conflict_are_unchanged():
    golden = json.loads(GOLDEN.read_text())
    root = Path(__file__).resolve().parent / "fixtures"
    for fx, want in golden.items():
        rep = cns.audit_network(root / fx / "network" / "network.json")
        c9 = dict(rep["check_9_direct_edges"])
        assert c9.pop("process_conflicts") == []
        assert c9 == want["check_9"], fx
        assert _check_section(cns.render_report(rep)) == want["render"], fx


# --- 2026-11-10: the "lowering process takes at most one activator" rule (Revision B, 2026-10-11)
# was dropped: it came from the Hill model; the log-linear ODE adds activators' shares, nothing collapses.

def test_a_lowering_process_with_several_activators_is_not_reported():
    nodes = [_n("FT1"), _n("FD"), _n("Floral_Transition", "PR"), _n("Ph", "P")]
    edges = [_e("FT1", "Floral_Transition"), _e("FD", "Floral_Transition"), _e("Floral_Transition", "Ph", -1)]
    c = _check(nodes, edges)
    assert c["passed"] and "process_lowering_hubs" not in c
