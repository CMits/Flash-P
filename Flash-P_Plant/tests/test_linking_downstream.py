"""Step 1 linking counts only a downstream route, and only the linking stage's own searches.

A tested gene is linked when a usable curated edge leaves it for a node other than the PHENOTYPE
node and that node reaches the phenotype. A regulator edge into the gene, or the gene's own
direct phenotype edge, does not link it. A gene counts as searched only when a query logged with
``"tag": "linking"`` names it (``lit_search.py --tag linking``).

Motivation: Grain Size in Rice (2026-10-07). 21 of the 52 direct inputs to the phenotype came
from linking workers that "linked" genes with a regulator edge (ABA -> KRP2) or the phenotype
edge itself, and TGW6 was never searched for its targets because a draft-time query had named it.
Spec: docs/superpowers/specs/2026-10-07-linking-downstream-design.md (untracked).
"""
import json

import linking_check as lc
import lit_search

META = {"phenotype_node": "Grain_Size"}
NODES = {"Grain_Size": "P", "Auxin": "H", "BG1": "G", "TGW6": "G", "KRP2": "G", "Abscisic_Acid": "H",
         "GS5": "G", "OsBAK1-7": "G", "OsNF-YC10": "G", "RGB1": "G", "GS3": "G"}
EDGES = [
    {"eid": "E001", "s": "Auxin", "t": "BG1", "x": 1, "d": "10.1/a"},
    {"eid": "E002", "s": "BG1", "t": "Grain_Size", "x": 1, "d": "10.1/a"},
    {"eid": "E003", "s": "TGW6", "t": "Grain_Size", "x": -1, "d": "10.1/b"},           # phenotype edge only
    {"eid": "E004", "s": "Abscisic_Acid", "t": "KRP2", "x": 1, "d": "10.1/c"},        # regulator in ...
    {"eid": "E005", "s": "KRP2", "t": "Grain_Size", "x": 1, "d": "10.1/c"},           # ... + phenotype edge
    {"eid": "E006", "s": "GS5", "t": "OsBAK1-7", "x": -1, "d": "10.1/d"},             # dead end ...
    {"eid": "E007", "s": "GS5", "t": "Grain_Size", "x": 1, "d": "10.1/d"},            # ... beside a direct edge
    {"eid": "E008", "s": "RGB1", "t": "Grain_Size", "x": 1, "d": "10.1/e"},
    {"eid": "E009", "s": "GS3", "t": "RGB1", "x": -1, "d": "10.1/e"},                 # linked through RGB1
]


def _test(i, g):
    return {"id": f"T{i:03d}", "g": g, "pt": "knockout", "ed": "up", "sp": "x", "d": "10.1/z", "qt": "q"}


TESTS = [_test(1, "TGW6"), _test(2, "KRP2"), _test(3, "GS5"), _test(4, "GS3"), _test(5, "BG1"),
         _test(6, "OsNF-YC10")]


def _net(tmp_path, edges=EDGES, log=()):
    d = tmp_path / "NET" / "data"
    d.mkdir(parents=True)
    (d / "curated_edges.json").write_text(json.dumps({"metadata": META, "nodes": NODES, "edges": edges}))
    (d / "perturbation_dataset.json").write_text(json.dumps({"metadata": META, "perturbations": TESTS}))
    (d / "lit_search_log.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    return d.parent


def _lines(capsys):
    return {l.split(" (")[0]: l for l in capsys.readouterr().out.splitlines() if "searched:" in l}


def test_only_an_edge_out_to_a_node_that_reaches_the_phenotype_links_a_gene(tmp_path, capsys):
    assert lc.main([str(_net(tmp_path))]) == 1
    lines = _lines(capsys)
    assert "phenotype edge only" in lines["TGW6"]
    assert "phenotype edge only" in lines["KRP2"]           # a regulator edge in does not link it
    assert "no path onward from OsBAK1-7" in lines["GS5"]   # its direct edge does not hide the dead end
    assert "no curated edge" in lines["OsNF-YC10"]
    assert "phenotype edge only" in lines["BG1"]            # Auxin -> BG1 is a regulator edge
    assert "GS3" not in lines                               # GS3 -| RGB1 -> Grain_Size


def test_a_gene_whose_out_edge_reaches_through_another_genes_phenotype_edge_is_linked(tmp_path, capsys):
    # TGW6 -> Auxin -> BG1 -> Grain_Size: BG1's own direct edge carries TGW6 to the phenotype
    net = _net(tmp_path, EDGES + [{"eid": "E010", "s": "TGW6", "t": "Auxin", "x": 1, "d": "10.1/b"}])
    lc.main([str(net)])
    assert "TGW6" not in _lines(capsys)


def test_only_queries_tagged_linking_count_as_searched(tmp_path, capsys):
    log = [{"query": "TITLE_ABS:(TGW6) AND TITLE_ABS:(grain)"},                       # draft-time
           {"query": "TITLE_ABS:(KRP2) AND TITLE_ABS:(target*)", "tag": "linking"},
           {"query": "TITLE_ABS:(OsBAK1-7) AND TITLE_ABS:(signal*)", "tag": "linking"},
           {"query": "TITLE_ABS:(OsNF-YC10)", "tag": "linking", "failed": True}]   # no answer
    lc.main([str(_net(tmp_path, log=log))])
    lines = _lines(capsys)
    assert lines["TGW6"].endswith("searched: no")
    assert lines["OsNF-YC10"].endswith("searched: no")
    assert lines["KRP2"].endswith("searched: yes")
    assert lines["GS5"].endswith("searched: yes")         # the dead end OsBAK1-7 was searched


def test_lit_search_logs_its_tag(tmp_path, monkeypatch, capsys):
    (tmp_path / "NET" / "data").mkdir(parents=True)
    monkeypatch.setattr(lit_search, "search", lambda q, s, n, sort: ("europepmc", [], False))
    assert lit_search.main([str(tmp_path / "NET"), "TITLE_ABS:(TGW6)", "--tag", "linking"]) == 0
    assert lit_search.main([str(tmp_path / "NET"), "TITLE_ABS:(GS5)"]) == 0
    rows = [json.loads(l) for l in (tmp_path / "NET" / "data" / "lit_search_log.jsonl").read_text().splitlines()]
    assert rows[0]["tag"] == "linking" and "tag" not in rows[1]


def test_a_gene_with_only_regulators_or_unusable_edges_out_is_its_own_dead_end(tmp_path, capsys):
    edges = EDGES + [{"eid": "E010", "s": "OsNF-YC10", "t": "Auxin", "x": 1, "d": "10.1/f", "gap": True}]
    lc.main([str(_net(tmp_path, edges))])
    lines = _lines(capsys)
    assert "no path onward from OsNF-YC10" in lines["OsNF-YC10"]   # its only edge out is a gap edge


def test_shared_bridge_queue_uses_reviewed_gaps_without_reopening_unrelated_targets(tmp_path, capsys):
    net = _net(tmp_path)
    merged = net / "data" / "step1_parts" / "merged"
    merged.mkdir(parents=True)
    (merged / "linking_1.json").write_text(json.dumps({"linking_decisions": [
        {"name": "TGW6", "outcome": "unresolved", "reason": "Measured response lacks a downstream connection", "bridge": {"node": "Signal_Response", "reason": "missing route"}},
        {"name": "KRP2", "outcome": "unresolved", "reason": "Same quantity lacks a connection", "bridge": {"node": "signal response", "reason": "missing route"}},
        {"name": "GS3", "outcome": "unresolved", "reason": "Previously unresolved", "bridge": {"node": "Signal_Response", "reason": "now connected"}},
    ]}))
    assert lc.main([str(net), "--bridge-queue"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["targets"] == 2
    assert len(result["groups"]) == 1
    assert {entry["name"] for entry in result["groups"][0]["targets"]} == {"TGW6", "KRP2"}


def test_declared_loci_legacy_multiple_components_and_reported_inputs_enter_queue(tmp_path, capsys):
    net = _net(tmp_path)
    data = net / "data"
    (data / "perturbation_dataset.json").write_text(json.dumps({"metadata": META, "perturbations": [
        {**_test(1, "TGW6 KRP2"), "pt": "dko"},
        _test(2, "OsGS3"),
        {**_test(3, "Cold_Stress"), "pt": "trt"},
        {**_test(4, "TGW6 S337A"), "pt": "gof"},
        {**_test(5, "GENE1/2/3"), "pt": "tko"},
    ]}))
    (data / "step1_report.json").write_text(json.dumps({"new_genes": [
        {"name": "OsGS3", "tests": ["T002"], "linking_edges": []},
        {"name": "Cold_Stress", "tests": ["T003"], "linking_edges": []},
    ]}))
    assert lc.main([str(net), "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    targets = {row["name"]: row for row in result["targets"]}
    assert targets["KRP2"]["tests"] == ["T001"]
    assert not targets["OsGS3"]["linked"]
    assert not targets["Cold_Stress"]["linked"]
    assert "S337A" not in targets
    assert {"GENE1", "GENE2", "GENE3"} <= targets.keys()


def test_archived_local_evidence_decision_is_reviewed_without_redundant_search(tmp_path, capsys):
    net = _net(tmp_path)
    data = net / "data"
    merged = data / "step1_parts" / "merged"
    merged.mkdir(parents=True)
    (merged / "linking_1.json").write_text(json.dumps({"part": "linking_1", "linking_decisions": [
        {"name": "TGW6", "outcome": "unresolved", "reason": "Saved Results report the phenotype but no mechanism.", "refs": []}
    ]}))
    assert lc.main([str(net), "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    row = next(row for row in result["targets"] if row["name"] == "TGW6")
    assert row["reviewed"] and not row["searched"]
    assert result["pending"] == result["totalUnlinked"] - 1


def test_focused_graph_review_includes_untested_intermediates_and_preserves_default_queue(tmp_path, capsys):
    net = _net(tmp_path)
    lc.main([str(net), "--json"])
    ordinary = json.loads(capsys.readouterr().out)
    assert "OsBAK1-7" not in {row["name"] for row in ordinary["targets"]}

    lc.main([str(net), "--include-network-nodes", "--json"])
    expanded = json.loads(capsys.readouterr().out)
    dead_end = next(row for row in expanded["unlinked"] if row["name"] == "OsBAK1-7")
    assert dead_end["tests"] == []
    assert dead_end["matchedNodes"] == ["OsBAK1-7"]
    assert dead_end["deadEnds"] == ["OsBAK1-7"]

    cur_path = net / "data" / "curated_edges.json"
    cur = json.loads(cur_path.read_text())
    cur["edges"].append({"eid": "E010", "s": "OsBAK1-7", "t": "RGB1", "x": 1, "d": "10.1/e"})
    cur_path.write_text(json.dumps(cur))
    lc.main([str(net), "--include-network-nodes", "--json"])
    revised = json.loads(capsys.readouterr().out)
    assert next(row for row in revised["targets"] if row["name"] == "OsBAK1-7")["linked"]
