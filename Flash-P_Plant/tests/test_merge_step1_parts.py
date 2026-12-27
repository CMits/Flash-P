"""merge_step1_parts.py — Step 1 workers run in parallel and write part files; the merge gives
sequential IDs, drops duplicates, fills step1_report.json and moves the parts aside.

Motivation: Step 1 ran in the main thread, whose context reached 260–560k tokens of search results
and was re-read on every later orchestration turn (analysis/search_budget).
"""
import json

import linking_check
import merge_step1_parts as msp

META = {"flash_p_version": "x", "build_variant": "debiasing", "phenotype": "Tiller Number",
        "species": "Oryza sativa", "created": "2026-10-02", "phenotype_node": "Tiller_Number",
        "phenotype_up": "up = more tillers"}


def _net(tmp_path):
    d = tmp_path / "NET" / "data"
    (d / "step1_parts").mkdir(parents=True)
    (d / "curated_edges.json").write_text(json.dumps({
        "metadata": META,
        "nodes": {"MOC1": "GENE", "D53": "GENE", "Tiller_Number": "PHENOTYPE"},
        "edges": [{"eid": "E001", "s": "MOC1", "t": "Tiller_Number", "x": 1, "d": "10.1038/a", "qt": "q"},
                  {"eid": "E002", "s": "D53", "t": "MOC1", "x": -1, "d": "10.1038/b", "qt": "q"}]}))
    (d / "perturbation_dataset.json").write_text(json.dumps({"metadata": META, "perturbations": [
        {"id": "T001", "g": "MOC1", "pt": "ko", "ed": "dn", "sp": "Oryza sativa", "d": "10.1038/a", "qt": "q"}]}))
    (d / "step1_report.json").write_text(json.dumps({"metadata": {k: META[k] for k in
                                                                  ("flash_p_version", "build_variant", "phenotype", "species", "created")},
                                                     "draft": {"edges": 2, "tests": 1}}))
    return d.parent


def _part(net, name, body):
    (net / "data" / "step1_parts" / f"{name}.json").write_text(json.dumps({"part": name, **body}))


def test_parts_are_merged_with_sequential_ids_and_duplicates_dropped(tmp_path, capsys):
    net = _net(tmp_path)
    _part(net, "discovery_genetic", {
        "nodes": {"TB1": "GENE"},
        "edges": [{"ref": "e1", "s": "TB1", "t": "MOC1", "x": -1, "d": "10.1111/c", "qt": "q"},
                  {"ref": "e2", "s": "D53", "t": "MOC1", "x": -1, "d": "10.1111/d", "qt": "q"},     # duplicate of E002
                  {"ref": "e3", "s": "Ghost", "t": "MOC1", "x": 1, "d": "10.1111/e", "qt": "q"}],   # no such node
        "tests": [{"ref": "t1", "g": "TB1 oe", "pt": "oe", "ed": "dn", "sp": "Oryza sativa", "d": "10.1111/c", "qt": "q"},
                  {"ref": "t2", "g": "moc1 ", "pt": "ko", "ed": "dn", "sp": "Oryza sativa", "d": "10.1038/a", "qt": "q"}],
        "discovery_queries": [{"query": "rice tiller mutant", "family": "genetic", "tests": ["t1", "t2"]}],
        "new_genes": [{"name": "TB1", "tests": ["t1"], "linking_edges": ["e1"]}]})
    _part(net, "discovery_treatment", {
        "tests": [{"ref": "t1", "g": "TB1 oe", "pt": "oe", "ed": "dn", "sp": "Oryza sativa", "d": "10.1111/c", "qt": "q"},
                  {"ref": "t2", "g": "GR24", "pt": "trt", "ed": "dn", "sp": "Oryza sativa", "d": "10.1111/f", "qt": "q"}],
        "discovery_queries": [{"query": "GR24 tiller rice", "family": "treatment", "tests": ["t2"]}]})
    _part(net, "linking_1", {"edges": [{"ref": "e1", "s": "TB1", "t": "D53", "x": 1, "d": "10.1111/g", "qt": "q"}],
                             "linking": [{"name": "TB1", "linking_edges": ["e1"]}, {"name": "D53", "linking_edges": ["e1"]}]})
    assert msp.main([str(net)]) == 0
    out = capsys.readouterr().out
    cur = json.loads((net / "data" / "curated_edges.json").read_text())
    ds = json.loads((net / "data" / "perturbation_dataset.json").read_text())
    rep = json.loads((net / "data" / "step1_report.json").read_text())
    assert [e["eid"] for e in cur["edges"]] == ["E001", "E002", "E003", "E004"]
    assert cur["edges"][2] == {"eid": "E003", "s": "TB1", "t": "MOC1", "x": -1, "d": "10.1111/c", "qt": "q"}
    assert cur["nodes"]["TB1"] == "GENE"
    assert [t["id"] for t in ds["perturbations"]] == ["T001", "T002", "T003"]             # moc1 and TB1 oe dropped once each
    assert ds["perturbations"][2]["g"] == "GR24"
    assert rep["discovery_queries"] == [{"query": "rice tiller mutant", "family": "genetic", "tests": ["T002"]},   # T001 was there
                                        {"query": "GR24 tiller rice", "family": "treatment", "tests": ["T003"]}]
    assert rep["new_genes"] == [{"name": "TB1", "tests": ["T002"], "linking_edges": ["E003", "E004"]}]  # D53 not discovered
    assert "an end is not a node" in out and "now 4 edges, 3 tests" in out
    assert not list((net / "data" / "step1_parts").glob("*.json"))
    assert len(list((net / "data" / "step1_parts" / "merged").glob("*.json"))) == 3
    assert msp.main([str(net)]) == 0 and "no part files" in capsys.readouterr().out


def test_fulltext_is_recorded_with_test_ids(tmp_path):
    net = _net(tmp_path)
    _part(net, "candidates", {"tests": [{"ref": "t1", "g": "D53 ko + Low_Nitrogen", "pt": "cmb", "ed": "up",
                                         "sp": "Oryza sativa", "d": "10.1111/h", "qt": "q"}],
                              "fulltext": {"papers": 12, "candidates": 40, "accepted": ["t1", "T001"]}})
    assert msp.main([str(net)]) == 0
    rep = json.loads((net / "data" / "step1_report.json").read_text())
    assert rep["fulltext"] == {"papers": 12, "candidates": 40, "accepted": ["T002"]}


def test_linking_check_shares_are_stable_and_cover_every_gene(tmp_path, capsys):
    net = _net(tmp_path)
    ds = net / "data" / "perturbation_dataset.json"
    d = json.loads(ds.read_text())
    d["perturbations"] += [{"id": f"T1{i:02d}", "g": f"OsGENE{i}", "pt": "ko", "ed": "up", "sp": "x", "d": "10.1111/z", "qt": "q"}
                           for i in range(7)]
    ds.write_text(json.dumps(d))
    seen = []
    for k in (1, 2, 3):
        linking_check.main([str(net), "--batch", f"{k}/3"])
        seen += [l.split()[0] for l in capsys.readouterr().out.splitlines() if "searched:" in l and "(" in l]
    # MOC1 has a regulator (D53 -| MOC1) and its phenotype edge, nothing downstream: not linked
    assert sorted(seen) == sorted(["MOC1"] + [f"OsGENE{i}" for i in range(7)])
    assert linking_check.main([str(net)]) == 1
    assert "not yet searched: 8" in capsys.readouterr().out


def test_source_check_lists_tested_and_branching_sources_in_stable_shares(tmp_path, capsys):
    """source_check.py — the upstream workers' list: genes and hormones with targets but no
    regulator, that a test names or that have two or more targets (ENVIRONMENT nodes never)."""
    import source_check
    net = _net(tmp_path)
    cur_p = net / "data" / "curated_edges.json"
    cur = json.loads(cur_p.read_text())
    cur["nodes"].update({"TB1": "GENE", "Strigolactone": "HORMONE", "Light": "ENVIRONMENT", "D14": "GENE"})
    cur["edges"] += [{"eid": "E003", "s": "TB1", "t": "Tiller_Number", "x": -1, "d": "10.1038/c", "qt": "q"},
                     {"eid": "E004", "s": "Strigolactone", "t": "D53", "x": -1, "d": "10.1038/d", "qt": "q"},
                     {"eid": "E005", "s": "Strigolactone", "t": "TB1", "x": 1, "d": "10.1038/d", "qt": "q"},
                     {"eid": "E006", "s": "Light", "t": "TB1", "x": -1, "d": "10.1038/e", "qt": "q"},
                     {"eid": "E007", "s": "Light", "t": "D53", "x": 1, "d": "10.1038/e", "qt": "q"},
                     {"eid": "E008", "s": "D14", "t": "D53", "x": -1, "d": "10.1038/f", "qt": "q"}]
    cur_p.write_text(json.dumps(cur))
    ds_p = net / "data" / "perturbation_dataset.json"
    ds = json.loads(ds_p.read_text())
    ds["perturbations"].append({"id": "T002", "g": "d14", "pt": "ko", "ed": "up", "sp": "Oryza sativa", "d": "10.1038/f", "qt": "q"})
    ds_p.write_text(json.dumps(ds))
    # D53 and TB1 are regulated; Light is ENVIRONMENT; D14 is tested; Strigolactone has 2 targets
    assert list(source_check.sources_to_audit(cur, ds["perturbations"])) == ["D14", "Strigolactone"]
    seen = []
    for k in (1, 2):
        assert source_check.main([str(net), "--batch", f"{k}/2"]) == 0
        seen += [l.split()[0] for l in capsys.readouterr().out.splitlines() if "targets" in l and "(" in l]
    assert seen == ["D14", "Strigolactone"]
    source_check.main([str(net)])
    assert "source nodes to search for regulators: 2" in capsys.readouterr().out


def test_a_node_one_part_declares_serves_another_part_and_tested_genes_become_nodes(tmp_path, capsys):
    """Grain Size in Rice (2026-10-08): linking workers 2 and 3 wrote TGW6 -> Auxin and four
    other edges without declaring TGW6 (a tested gene with no node yet), so the merge left them
    out and a second round of workers had to find them again."""
    net = _net(tmp_path)
    ds = json.loads((net / "data" / "perturbation_dataset.json").read_text())
    ds["perturbations"].append({"id": "T002", "g": "tgw6 ko", "pt": "ko", "ed": "up", "sp": "Oryza sativa",
                                "d": "10.1038/c", "qt": "q"})
    (net / "data" / "perturbation_dataset.json").write_text(json.dumps(ds))
    _part(net, "linking_1", {"edges": [{"ref": "e1", "s": "TGW6", "t": "Auxin", "x": 1, "d": "10.1111/a", "qt": "q"},
                                       {"ref": "e2", "s": "TGW6", "t": "Ghost", "x": 1, "d": "10.1111/b", "qt": "q"}]})
    _part(net, "linking_2", {"nodes": {"Auxin": "H"},
                             "edges": [{"ref": "e1", "s": "Auxin", "t": "MOC1", "x": 1, "d": "10.1111/c", "qt": "q"}]})
    assert msp.main([str(net)]) == 0
    out = capsys.readouterr().out
    cur = json.loads((net / "data" / "curated_edges.json").read_text())
    assert {(e["s"], e["t"]) for e in cur["edges"]} >= {("TGW6", "Auxin"), ("Auxin", "MOC1")}
    assert cur["nodes"]["TGW6"] == "G" and cur["nodes"]["Auxin"] == "H"
    assert "node TGW6: added as a tested gene" in out
    assert "TGW6 -> Ghost: an end is not a node; left out" in out


def test_check_lists_the_edges_a_merge_would_leave_out(tmp_path, capsys):
    net = _net(tmp_path)
    _part(net, "linking_1", {"nodes": {"Auxin": "H"},
                             "edges": [{"ref": "e1", "s": "MOC1", "t": "Auxin", "x": 1, "d": "10.1111/a", "qt": "q"},
                                       {"ref": "e2", "s": "Auxin", "t": "Cytokinin", "x": -1, "d": "10.1111/b", "qt": "q"}]})
    part = str(net / "data" / "step1_parts" / "linking_1.json")
    assert msp.main([str(net), "--check", part]) == 1
    out = capsys.readouterr().out
    assert "edge e2 Auxin -> Cytokinin: Cytokinin is not a node" in out and "e1" not in out.split("\n")[0]
    assert (net / "data" / "step1_parts" / "linking_1.json").exists()         # nothing merged
    _part(net, "linking_1", {"nodes": {"Auxin": "H", "Cytokinin": "H"},
                             "edges": [{"ref": "e2", "s": "Auxin", "t": "Cytokinin", "x": -1, "d": "10.1111/b", "qt": "q"}]})
    assert msp.main([str(net), "--check", part]) == 0 and "ok" in capsys.readouterr().out


def _numbered(net, name, n, body):
    (net / "data" / "step1_parts" / f"{name}.{n}.json").write_text(json.dumps({"part": name, **body}))


def test_numbered_files_of_one_part_are_merged_as_one_part(tmp_path, capsys):
    """A worker saves new records to <part>.json, <part>.2.json, … instead of rewriting one
    growing file; refs run on across its files (token audit 2026-10-08)."""
    net = _net(tmp_path)
    _part(net, "discovery_genetic", {
        "nodes": {"TB1": "GENE"},
        "edges": [{"ref": "e1", "s": "TB1", "t": "MOC1", "x": -1, "d": "10.1111/c", "qt": "q"}],
        "tests": [{"ref": "t1", "g": "TB1 oe", "pt": "oe", "ed": "dn", "sp": "Oryza sativa", "d": "10.1111/c", "qt": "q"}],
        "discovery_queries": [{"query": "q1", "family": "genetic", "tests": ["t1"]}]})
    _numbered(net, "discovery_genetic", 2, {
        "nodes": {"HTD1": "GENE"},
        "edges": [{"ref": "e2", "s": "HTD1", "t": "TB1", "x": 1, "d": "10.1111/d", "qt": "q"}],
        "tests": [{"ref": "t2", "g": "HTD1 ko", "pt": "ko", "ed": "up", "sp": "Oryza sativa", "d": "10.1111/d", "qt": "q"}],
        "discovery_queries": [{"query": "q2", "family": "genetic", "tests": ["t2"]}],
        "new_genes": [{"name": "TB1", "tests": ["t1"], "linking_edges": ["e1"]},       # refs from file 1
                      {"name": "HTD1", "tests": ["t2"], "linking_edges": ["e2"]}]})
    assert msp.main([str(net)]) == 0
    out = capsys.readouterr().out
    rep = json.loads((net / "data" / "step1_report.json").read_text())
    cur = json.loads((net / "data" / "curated_edges.json").read_text())
    assert [e["eid"] for e in cur["edges"]] == ["E001", "E002", "E003", "E004"]
    assert [q["tests"] for q in rep["discovery_queries"]] == [["T002"], ["T003"]]
    assert rep["new_genes"] == [{"name": "TB1", "tests": ["T002"], "linking_edges": ["E003"]},
                                {"name": "HTD1", "tests": ["T003"], "linking_edges": ["E004"]}]
    assert out.count("discovery_genetic") == 1 and "2 files" in out
    merged = sorted(p.name for p in (net / "data" / "step1_parts" / "merged").glob("*.json"))
    assert merged == ["discovery_genetic.2.json", "discovery_genetic.json"]


def test_check_reads_every_file_of_the_part(tmp_path, capsys):
    net = _net(tmp_path)
    _part(net, "linking_1", {"nodes": {"TB1": "GENE"}, "edges": []})
    _numbered(net, "linking_1", 2, {"edges": [{"ref": "e1", "s": "TB1", "t": "MOC1", "x": -1, "d": "10.1/x", "qt": "q"}]})
    path = net / "data" / "step1_parts" / "linking_1.2.json"
    assert msp.main([str(net), "--check", str(path)]) == 0       # TB1 declared in the first file
    assert "ok" in capsys.readouterr().out


def test_part_groups_by_file_name():
    assert msp.part_group("discovery_genetic.json") == ("discovery_genetic", 1)
    assert msp.part_group("discovery_genetic.2.json") == ("discovery_genetic", 2)
    assert msp.part_group("linking_1.json") == ("linking_1", 1)
    assert msp.part_group("linking_1.10.json") == ("linking_1", 10)


def test_a_ref_used_twice_in_one_part_is_refused(tmp_path, capsys):
    """Review: a worker that restarts its numbering in a later file would point earlier lists at
    the wrong record; the part is refused and left in place."""
    net = _net(tmp_path)
    _part(net, "linking_1", {"nodes": {"TB1": "GENE"},
                             "edges": [{"ref": "e1", "s": "TB1", "t": "MOC1", "x": -1, "d": "10.1111/a", "qt": "q"}],
                             "linking": [{"name": "TB1", "linking_edges": ["e1"]}]})
    _numbered(net, "linking_1", 2, {"edges": [{"ref": "e1", "s": "D53", "t": "TB1", "x": 1, "d": "10.1111/b", "qt": "q"}]})
    path = net / "data" / "step1_parts" / "linking_1.2.json"
    assert msp.main([str(net), "--check", str(path)]) == 1
    assert "e1" in capsys.readouterr().out
    assert msp.main([str(net)]) == 1
    out = capsys.readouterr().out
    assert "e1" in out and "left in place" in out
    assert (net / "data" / "step1_parts" / "linking_1.2.json").exists()


def test_merge_preserves_initial_coverage_checklist(tmp_path):
    net = _net(tmp_path)
    path = net / "data" / "step1_report.json"
    report = json.loads(path.read_text())
    coverage = [{"topic": "Bud outgrowth", "modality": "developmental", "status": "covered"}]
    report["draft"]["coverage"] = coverage
    path.write_text(json.dumps(report))
    _part(net, "discovery_treatment", {
        "tests": [{"ref": "t1", "g": "GR24", "pt": "trt", "ed": "dn",
                   "sp": "Oryza sativa", "d": "10.1111/z", "qt": "q"}],
    })
    assert msp.main([str(net)]) == 0
    assert json.loads(path.read_text())["draft"] == {"edges": 2, "tests": 1, "coverage": coverage}


def test_same_contrast_in_distinct_species_is_preserved(tmp_path):
    net = _net(tmp_path)
    _part(net, "discovery_genetic", {"tests": [
        {"ref": "t1", "g": "MOC1", "pt": "ko", "ed": "dn", "sp": "Oryza sativa",
         "d": "10.1038/a", "qt": "q"},
        {"ref": "t2", "g": "MOC1", "pt": "ko", "ed": "dn", "sp": "Oryza glaberrima",
         "d": "10.1038/a", "qt": "q"},
    ]})
    assert msp.main([str(net)]) == 0
    tests = json.loads((net / "data" / "perturbation_dataset.json").read_text())["perturbations"]
    assert [test["sp"] for test in tests] == ["Oryza sativa", "Oryza glaberrima"]


def test_candidate_ledger_covers_every_grounded_row_before_merge(tmp_path):
    net = _net(tmp_path)
    candidate_dir = net / "data" / "results_candidates"
    candidate_dir.mkdir()
    (candidate_dir / "_table.json").write_text(json.dumps([
        {"id": "C001", "status": "kept", "doi": "10.1111/h", "qt": "q"},
        {"id": "C002", "status": "kept", "doi": "10.1038/a", "qt": "q"},
        {"id": "C003", "status": "not_verbatim", "doi": "10.1111/h", "qt": "bad"},
    ]))
    part = {
        "tests": [{"ref": "t1", "g": "D53 ko", "pt": "ko", "ed": "up",
                   "sp": "Oryza sativa", "d": "10.1111/h", "qt": "q"}],
        "decisions": [{"id": "C001", "outcome": "accepted", "reason": "Direct tiller outcome", "refs": ["t1"]}],
        "fulltext": {"papers": 2, "candidates": 2, "accepted": ["t1"]},
    }
    _part(net, "candidates", part)
    before = (net / "data" / "perturbation_dataset.json").read_bytes()
    assert msp.main([str(net)]) == 1
    assert (net / "data" / "perturbation_dataset.json").read_bytes() == before
    part["decisions"].append({"id": "C002", "outcome": "duplicate", "reason": "Same contrast", "refs": ["T001"]})
    part["tests"][0]["qt"] = "changed"
    _part(net, "candidates", part)
    assert msp.main([str(net)]) == 1
    part["tests"][0]["qt"] = "q"
    _part(net, "candidates", part)
    assert msp.main([str(net)]) == 0
    ledger = json.loads((candidate_dir / "_assessment.json").read_text())
    assert (ledger["reviewed"], ledger["accepted"], ledger["duplicate"]) == (2, 1, 1)


def test_upstream_source_queue_uses_reported_loci_and_ignores_unconfirmed_regulators():
    import source_check

    cur = {
        "metadata": {"phenotype_node": "Phenotype"},
        "nodes": {"MixedCaseGene": "G", "Hormone": "H", "Environment": "E", "Phenotype": "P"},
        "edges": [
            {"s": "MixedCaseGene", "t": "Phenotype", "x": 1},
            {"s": "Hormone", "t": "Phenotype", "x": 1},
            {"s": "Environment", "t": "MixedCaseGene", "x": 1, "gap": True},
            {"s": "Environment", "t": "Phenotype", "x": 1},
        ],
    }
    tests = [
        {"id": "T001", "g": "MixedCaseGene", "pt": "ko", "sp": "Species"},
        {"id": "T002", "g": "Hormone", "pt": "trt", "sp": "Species"},
    ]
    report = {"new_genes": [{"name": "MixedCaseGene", "tests": ["T001"]}]}
    result = source_check.sources_to_audit(cur, tests, report)
    assert set(result) == {"MixedCaseGene", "Hormone"}
    assert result["MixedCaseGene"]["tests"] == ["T001"]
    assert result["Hormone"]["species"] == ["Species"]
