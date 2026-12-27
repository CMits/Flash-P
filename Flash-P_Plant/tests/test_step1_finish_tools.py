"""step1_audit.py and step1_edit.py — the Step 1 finish job's compact view and batch edits.

Motivation (token audit, 2026-10-08): the finish job printed all edges and tests with ad-hoc
scripts, read the over-long output back from files in pieces, and made ~60 single Edit calls,
each a turn that re-read a 150–190k-token context.
"""
import json

import step1_audit as sa
import step1_edit as se

META = {"flash_p_version": "x", "build_variant": "debiasing", "phenotype": "Tiller Number",
        "species": "Oryza sativa", "created": "2026-10-02", "phenotype_node": "Tiller_Number",
        "phenotype_up": "up = more tillers"}


def _net(tmp_path):
    d = tmp_path / "NET" / "data"
    d.mkdir(parents=True)
    (d / "curated_edges.json").write_text(json.dumps({
        "metadata": META,
        "nodes": {"D14": "GENE", "D53": "GENE", "MOC1": "GENE", "TB1": "GENE", "Tiller_Number": "PHENOTYPE"},
        "edges": [{"eid": "E001", "s": "MOC1", "t": "Tiller_Number", "x": 1, "d": "10.1111/a", "qt": "MOC1 promotes tillers."},
                  {"eid": "E002", "s": "D53", "t": "MOC1", "x": 1, "d": "10.1111/b", "qt": "D53 activates MOC1."},
                  {"eid": "E003", "s": "D53", "t": "Tiller_Number", "x": 1, "d": "10.1111/c", "qt": "d53 has more tillers."},
                  {"eid": "E004", "s": "D14", "t": "D53", "x": -1, "d": "10.1111/d", "qt": "D14 degrades D53."},
                  {"eid": "E005", "s": "D53", "t": "MOC1", "x": 1, "d": "10.1111/e", "qt": "D53 and MOC1 again."},
                  {"eid": "E006", "s": "TB1", "t": "Tiller_Number", "x": 1, "d": "10.1111/f", "qt": "TB1 raises tillers."}]}))
    (d / "perturbation_dataset.json").write_text(json.dumps({"metadata": META, "perturbations": [
        {"id": "T001", "g": "MOC1", "pt": "ko", "ed": "dn", "sp": "Oryza sativa", "d": "10.1111/a", "qt": "moc1 has no tillers."},
        {"id": "T002", "g": "D53", "pt": "gof", "ed": "up", "d": "10.1111/c", "qt": "d53 has more tillers."},
        {"id": "T003", "g": "TB1", "pt": "oe", "ed": "sideways", "sp": "Oryza sativa", "d": "10.1111/f", "qt": "q"}]}))
    (d / "step1_report.json").write_text(json.dumps({
        "metadata": {k: META[k] for k in ("flash_p_version", "build_variant", "phenotype", "species", "created")},
        "draft": {"edges": 4, "tests": 1},
        "discovery_queries": [{"query": "q", "family": "genetic", "tests": ["T002", "T003"]}],
        "new_genes": [{"name": "TB1", "tests": ["T003"], "linking_edges": ["E006", "E005"]}],
        "fulltext": {"papers": 2, "candidates": 3, "accepted": ["T002"]}}))
    return d.parent


def test_audit_lists_duplicates_shortcuts_and_test_problems(tmp_path, capsys):
    net = _net(tmp_path)
    assert sa.main([str(net)]) == 0
    out = capsys.readouterr().out
    assert "D53 -> MOC1: E002 (+), E005 (+)" in out
    assert "E003 D53 -> Tiller_Number (+)" in out and "D53 -> MOC1 -> Tiller_Number" in out
    assert not any(line.startswith("E001 ") for line in out.splitlines())   # no other path to the phenotype
    assert "T002: no sp" in out and "T003: ed 'sideways'" in out
    assert "moc1 has no tillers" not in out                                    # quotes only on request
    assert sa.main([str(net), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["shortcutIds"] == ["E003"]


def test_audit_pages_quotes_below_the_inline_limit(tmp_path, capsys):
    net = _net(tmp_path)
    assert sa.main([str(net), "--tests", "--page-chars", "120"]) == 0
    first = capsys.readouterr().out
    assert "T001 | MOC1 | ko | dn | Oryza sativa | 10.1111/a :: moc1 has no tillers." in first
    assert "page 1/" in first and "--page 2" in first
    assert sa.main([str(net), "--tests", "--page-chars", "120", "--page", "2"]) == 0
    assert "T002" in capsys.readouterr().out
    assert sa.main([str(net), "--edges", "--ids", "E004"]) == 0
    out = capsys.readouterr().out
    assert "E004 D14 -| D53 | 10.1111/d :: D14 degrades D53." in out and "E001" not in out


def test_edit_applies_a_batch_and_keeps_the_report_consistent(tmp_path, capsys):
    net = _net(tmp_path)
    edits = net / "edits.json"
    edits.write_text(json.dumps({"merge_edges": {"E005": "E002"}, "remove_edges": ["E003"],
                                 "remove_tests": ["T003"],
                                 "set_tests": {"T002": {"sp": "Oryza sativa"}},
                                 "set_edges": {"E004": {"qt": None}}}))
    assert se.main([str(net), str(edits)]) == 0
    d = net / "data"
    cur = json.loads((d / "curated_edges.json").read_text())
    ds = json.loads((d / "perturbation_dataset.json").read_text())
    rep = json.loads((d / "step1_report.json").read_text())
    assert [e["eid"] for e in cur["edges"]] == ["E001", "E002", "E004", "E006"]
    assert "qt" not in cur["edges"][2]
    assert [t["id"] for t in ds["perturbations"]] == ["T001", "T002"]
    assert ds["perturbations"][1]["sp"] == "Oryza sativa"
    assert rep["discovery_queries"][0]["tests"] == ["T002"]
    assert rep["new_genes"] == [{"name": "TB1", "tests": [], "linking_edges": ["E006", "E002"]}]
    out = capsys.readouterr().out
    assert "edges -2" in out and "tests -1" in out


def test_edit_changes_nothing_when_an_id_is_unknown(tmp_path, capsys):
    net = _net(tmp_path)
    before = (net / "data" / "curated_edges.json").read_text()
    edits = net / "edits.json"
    edits.write_text(json.dumps({"remove_edges": ["E003", "E999"]}))
    assert se.main([str(net), str(edits)]) == 1
    assert (net / "data" / "curated_edges.json").read_text() == before
    assert "E999" in capsys.readouterr().out


def test_finish_archives_original_and_verifies_batch(tmp_path, capsys):
    net = _net(tmp_path)
    data = net / "data"
    (data / "step1_finish_review.json").write_text("{}")
    edits = data / "step1_edits.json"
    edits.write_text(json.dumps({"remove_tests": ["T003"], "set_tests": {"T002": {"sp": "Oryza sativa"}}}))
    original = (data / "perturbation_dataset.json").read_bytes()
    assert se.main([str(net), str(edits)]) == 0
    assert (data / "finish_prior/perturbation_dataset.json").read_bytes() == original
    assert se.main([str(net), str(edits), "--verify"]) == 0
    result = json.loads((data / "perturbation_dataset.json").read_text())
    result["perturbations"][0]["ed"] = "up"
    (data / "perturbation_dataset.json").write_text(json.dumps(result))
    assert se.main([str(net), str(edits), "--verify"]) == 1
    assert "do not match the recorded batch" in capsys.readouterr().out


def test_edit_refuses_fields_the_records_do_not_have(tmp_path, capsys):
    net = _net(tmp_path)
    edits = net / "edits.json"
    edits.write_text(json.dumps({"set_tests": {"T001": {"colour": "red"}}}))
    assert se.main([str(net), str(edits)]) == 1
    assert "colour" in capsys.readouterr().out


def test_edit_writes_nothing_that_fails_the_schema(tmp_path, capsys):
    """Review: values were written first and validated after."""
    net = _net(tmp_path)
    before = {f: (net / "data" / f).read_text() for f in ("curated_edges.json", "perturbation_dataset.json")}
    edits = net / "edits.json"
    for batch in ({"set_tests": {"T001": {"ed": "sideways"}}}, {"set_edges": {"E001": {"x": 5}}}):
        edits.write_text(json.dumps(batch))
        assert se.main([str(net), str(edits)]) == 1
        for f, text in before.items():
            assert (net / "data" / f).read_text() == text


def test_edit_refuses_an_edge_end_that_is_not_a_node(tmp_path, capsys):
    net = _net(tmp_path)
    before = (net / "data" / "curated_edges.json").read_text()
    edits = net / "edits.json"
    edits.write_text(json.dumps({"set_edges": {"E001": {"s": "NoSuchNode"}}}))
    assert se.main([str(net), str(edits)]) == 1
    assert "NoSuchNode" in capsys.readouterr().out
    assert (net / "data" / "curated_edges.json").read_text() == before
