"""builder_tests.py — the tests the BUILDER builds with, minus a held-back fifth.

The held-back fifth (data/holdout.json) is drawn once, stratified by observed direction, by a
stable hash of the test ID; the baseline fit on it is the honest check, since the builder never
saw those tests. Motivation: analysis/equation_benchmark (the builder's restraint at hubs did not
protect fit) and the rice run where it left out 38 linked, tested genes.
"""
import json

import pytest

import builder_tests as bt


def _net(tmp_path, n_up=10, n_dn=10, n_nc=5):
    d = tmp_path / "NET" / "data"
    d.mkdir(parents=True)
    meta = {"phenotype_node": "Tiller_Number"}
    (d / "curated_edges.json").write_text(json.dumps({
        "metadata": meta,
        "nodes": {"MOC1": "GENE", "D53": "GENE", "OsHAK5": "GENE", "WRKY53": "GENE",
                  "Bud_Outgrowth": "PROCESS", "Tiller_Number": "PHENOTYPE"},
        "edges": [{"eid": "E001", "s": "MOC1", "t": "Bud_Outgrowth", "x": 1, "d": "10.1111/a.1"},
                  {"eid": "E002", "s": "Bud_Outgrowth", "t": "Tiller_Number", "x": 1, "d": "10.1111/a.1"},
                  {"eid": "E003", "s": "D53", "t": "Bud_Outgrowth", "x": 1, "d": "10.1111/a.1", "v": "q"},
                  {"eid": "E004", "s": "OsHAK5", "t": "Tiller_Number", "x": 1, "d": "10.1111/a.1"}]}))
    tests, k = [], 0
    for ed, n in (("up", n_up), ("dn", n_dn), ("nc", n_nc)):
        for _ in range(n):
            k += 1
            gene = ["MOC1", "D53 (d53)", "OsHAK5", "WRKY53", "OsFWL4"][k % 5]
            tests.append({"id": f"T{k:03d}", "g": gene, "pt": "knockout", "ed": ed, "sp": "Oryza sativa",
                          "d": "10.1111/a.1", "qt": "x"})
    (d / "perturbation_dataset.json").write_text(json.dumps({"metadata": meta, "perturbations": tests}))
    return d.parent


def test_holdout_is_a_stratified_fifth_drawn_once(tmp_path, capsys):
    net = _net(tmp_path)
    assert bt.main([str(net)]) == 0
    held = json.loads((net / "data" / "holdout.json").read_text())["held_out"]
    assert len(held) == 5                                   # 2 of 10 up, 2 of 10 dn, 1 of 5 nc
    tests = {t["id"]: t["ed"] for t in json.loads((net / "data" / "perturbation_dataset.json").read_text())["perturbations"]}
    assert sorted(tests[t] for t in held) == ["dn", "dn", "nc", "up", "up"]
    assert held == bt.draw_holdout(list(tests.items()))     # deterministic
    out = capsys.readouterr().out
    for t in held:
        assert f"{t} " not in out                           # held-back tests are never shown
    # a second run keeps the first draw even if the tests change
    p = net / "data" / "perturbation_dataset.json"
    data = json.loads(p.read_text())
    data["perturbations"].append({"id": "T999", "g": "MOC1", "pt": "knockout", "ed": "up", "sp": "x", "d": "x", "qt": "x"})
    p.write_text(json.dumps(data))
    bt.main([str(net)])
    assert json.loads((net / "data" / "holdout.json").read_text())["held_out"] == held


def test_ungrounded_visible_tests_are_excluded_without_exposing_holdout(tmp_path, capsys):
    net = _net(tmp_path)
    data = net / "data"
    dataset = data / "perturbation_dataset.json"
    doc = json.loads(dataset.read_text())
    held = bt.draw_holdout((t["id"], t["ed"]) for t in doc["perturbations"])
    ungrounded = next(t for t in doc["perturbations"] if t["id"] not in held)
    ungrounded["v"] = "q"
    dataset.write_text(json.dumps(doc))
    (data / "evidence.json").write_text(json.dumps({
        "edges": [{"eid": "E001", "judgement": "supported"}],
        "tests": [{"id": held[0], "quote": "held out evidence"}],
    }))
    assert bt.main([str(net)]) == 0
    output = capsys.readouterr().out
    ids = {line.split()[0] for line in output.splitlines() if line.startswith("T")}
    assert not ids.intersection(held)
    assert ungrounded["id"] not in ids
    assert len(ids) == 19
    assert json.loads((data / "holdout.json").read_text())["held_out"] == held
    assert json.loads((data / "builder_edge_evidence.json").read_text()) == {
        "edges": [{"eid": "E001", "judgement": "supported"}],
    }


def test_table_shows_each_gene_and_how_it_links(tmp_path, capsys):
    net = _net(tmp_path)
    bt.main([str(net)])
    out = capsys.readouterr().out
    lines = {l.split()[0]: l for l in out.splitlines() if l.startswith("T")}
    shown = [l for l in lines.values()]
    assert any("MOC1" in l and "[MOC1: linked]" in l for l in shown)
    assert any("D53 (d53)" in l and "[D53: ungrounded link only]" in l for l in shown)
    assert any("OsHAK5" in l and "[OsHAK5: phenotype edge only]" in l for l in shown)
    assert any("OsFWL4" in l and "[OsFWL4: no curated node]" in l for l in shown)
    assert "WRKY53: no curated edge" in out
    assert "tests shown 20 of 25 (5 held back)" in out


def test_heldout_fit_splits_a_results_file(tmp_path):
    net = _net(tmp_path)
    bt.main([str(net)])
    held = set(json.loads((net / "data" / "holdout.json").read_text())["held_out"])
    rows = [{"test_id": f"T{k:03d}", "correct": k % 2 == 0} for k in range(1, 26)]
    seen, heldout = bt.split_fit(rows, held)
    exp_h = [r["correct"] for r in rows if r["test_id"] in held]
    exp_s = [r["correct"] for r in rows if r["test_id"] not in held]
    assert heldout == pytest.approx(round(100 * sum(exp_h) / len(exp_h), 1))
    assert seen == pytest.approx(round(100 * sum(exp_s) / len(exp_s), 1))
    assert bt.split_fit(rows, set()) == (pytest.approx(48.0), None)


def test_export_reports_baseline_fit_on_seen_and_held_back_tests(shared_dir, net_copy):
    import export_supplementary as ex
    net = net_copy("Stay_Green_In_Sorghum")
    cols = ex.fit_columns(net)
    assert cols["tests_held_out"] == "" and cols["fit_heldout_baseline"] == ""   # no holdout.json: blank
    rows = json.loads((net / "validation" / "ode_validation_results.json").read_text())["detailed_results"]
    held = sorted(r["test_id"] for r in rows)[:5]
    (net / "data" / "holdout.json").write_text(json.dumps({"held_out": held}))
    cols = ex.fit_columns(net)
    assert cols["tests_held_out"] == 5
    assert cols["fit_seen_baseline"] != "" and cols["fit_heldout_baseline"] != ""
    assert {"tests_held_out", "fit_seen_baseline", "fit_heldout_baseline"} <= set(ex.FIT_COLUMNS)


def _nodes(*specs):
    return {"nodes": [{"id": i, "ty": ty, **({"mb": mb} if mb else {})} for i, ty, mb in specs]}


def test_encode_reads_the_plain_test_wordings():
    k2n, comp, genes = bt.node_keys(_nodes(("Ghd7", "G", None), ("Hd1", "G", None), ("Day_Length", "E", None),
                                           ("Strigolactone", "H", None), ("D27", "G", None), ("TaD27", "G", None),
                                           ("SMXL", "PC", ["SMXL6", "SMXL7", "SMXL8"])))
    enc = lambda g, pt: bt.encode({"g": g, "pt": pt}, k2n, comp, genes)[0]   # noqa: E731
    assert enc("Ghd7", "knockout") == {"m": {"Ghd7": 0.0}, "exo": {}, "cb": "WT", "bm": {}}
    assert enc("ghd7 hd1", "double_knockout")["m"] == {"Ghd7": 0.0, "Hd1": 0.0}
    assert enc("Ghd7 oe + Day_Length", "combined") == {"m": {"Ghd7": 2.0}, "exo": {"Day_Length": 1.0},
                                                     "cb": "condition", "bm": {}}
    assert enc("Strigolactone", "treatment") == {"m": {}, "exo": {"Strigolactone": 1.0}, "cb": "WT", "bm": {}}
    assert enc("d27 + Strigolactone", "rescue") == {"m": {"D27": 0.0}, "exo": {"Strigolactone": 1.0},
                                                   "cb": "mutant", "bm": {}}
    assert enc("Ghd7 ko in hd1 background", "epistasis") == {"m": {"Hd1": 0.0, "Ghd7": 0.0}, "exo": {},
                                                             "cb": "epistasis", "bm": {"Hd1": 0.0}}
    assert enc("SMXL6", "knockout")["m"] == {"SMXL": 0.997}                  # one paralog of a composite
    assert enc("SMXL6 SMXL7 SMXL8", "triple_knockout")["m"] == {"SMXL": 0.0}
    assert enc("D27", "knockout")["m"] == {"D27": 0.0}                       # own name before TaD27's alias
    # left to Step 3: free text, a second perturbed gene, a non-gene "mutant", a missing node
    for g, pt in (("LAX1 (weak allele)", "loss_of_function"), ("d3 + TB1 oe vs d3", "rescue"),
                  ("Day_Length + Ghd7", "rescue"), ("Ghd7 + Hd1", "rescue"), ("Jasmonate deficient", "knockout")):
        assert enc(g, pt) is None, g
    assert bt.encode({"g": "OsFWL4", "pt": "knockout"}, k2n, comp, genes) == (None, "OsFWL4 not in network")


def test_table_predicts_the_shown_tests_once_equations_exist(tmp_path, capsys):
    net = _net(tmp_path)
    (net / "network").mkdir()
    (net / "network" / "network.json").write_text(json.dumps(_nodes(
        ("MOC1", "G", None), ("Bud_Outgrowth", "PR", None), ("Tiller_Number", "P", None))))
    (net / "network" / "algebraic_equations.json").write_text(json.dumps({
        "metadata": {"phenotype_node": "Tiller_Number"},
        "equations": [{"n": "MOC1", "ty": "GENE", "src": True, "a": [], "inh": []},
                      {"n": "Bud_Outgrowth", "ty": "PROCESS", "src": False, "a": ["MOC1"], "inh": []},
                      {"n": "Tiller_Number", "ty": "PHENOTYPE", "src": False, "a": ["Bud_Outgrowth"], "inh": []}]}))
    bt.main([str(net)])
    out = capsys.readouterr().out
    held = set(json.loads((net / "data" / "holdout.json").read_text())["held_out"])
    moc1 = [l for l in out.splitlines() if l.startswith("T") and "| MOC1 |" in l]
    assert moc1 and all("ODE dn" in l and "algebraic" not in l for l in moc1)  # an activator knocked out
    for l in moc1:
        assert ("fits" in l) == ("| dn |" in l) and ("MISFIT" in l) == ("| dn |" not in l)
    assert all(l.split()[0] not in held for l in moc1)
    assert "not predicted: OsFWL4 not in network" in out
    shown_moc1 = len(moc1)
    fits = sum("| dn |" in l for l in moc1)
    changed = sum("| nc |" not in l for l in moc1)
    assert f"predicted {shown_moc1} of 20 shown tests" in out
    assert (f"the best of the validator's sweep on these tests) fits {fits} of {changed} (" in out
            and "tests whose phenotype changed (the reported fit)" in out)
    assert f"and 0 of {shown_moc1 - changed} (0%) with no change" in out   # the ODE moves on any knockout


def test_validators_report_the_ode_and_choose_parameters_on_the_shown_tests(tmp_path):
    import best_model as bm
    from validation_common import held_out_ids, selection_fit
    r = lambda f: {"metrics": {"overall_accuracy": f, "mcc": 0.5}}           # noqa: E731
    assert bm.reported_method({"Algebraic": r(95), "ODE": r(80), "RWR": r(90)}) == "ODE"
    assert bm.reported_method({"Algebraic": r(95), "RWR": r(90)}) == "Algebraic"   # no ODE results
    net = _net(tmp_path)
    assert held_out_ids(net) == set()
    bt.main([str(net)])
    held = held_out_ids(net)
    assert len(held) == 5
    rows = [{"test_id": f"T{k:03d}", "correct": f"T{k:03d}" not in held} for k in range(1, 26)]
    report = {"metrics": {"overall_accuracy": 80.0}, "detailed_results": rows}
    assert selection_fit(report, held) == 100.0                  # held-back misses do not count
    assert selection_fit(report, set()) == 80.0


def test_reported_fit_is_on_tests_whose_phenotype_changed():
    import best_model as bm
    from validation_common import TestResult, calculate_metrics, selection_fit
    rows = [("T1", "increased", "increased"), ("T2", "decreased", "increased"),
            ("T3", "unchanged", "increased"), ("T4", "unchanged", "unchanged")]
    res = [TestResult(test_id=t, gene="G", perturbation_type="knockout", gene_modifier=0.0, wt_value=1.0,
                      perturbed_value=1.0, comparison_baseline="WT", comparison_baseline_value=1.0, ratio=1.0,
                      log2_fold_change=0.0, direction_threshold=0.01, predicted_direction=p,
                      expected_direction=e, correct=p == e, phenotype_node="P", converged=True, iterations=1) for t, e, p in rows]
    m = calculate_metrics(res)
    assert (m["changed_fit"], m["changed_total"], m["unchanged_fit"], m["unchanged_total"]) == (50.0, 2, 50.0, 2)
    assert m["overall_accuracy"] == 50.0
    report = {"metrics": m, "detailed_results": [{"test_id": t, "expected_direction": e, "correct": p == e}
                                                  for t, e, p in rows]}
    assert bm.fit_of(report) == 50.0 and bm.unchanged_fit_of(report) == 50.0
    assert bm.fit_of({"metrics": {"overall_accuracy": 70.0}}) == 70.0    # a result file from before
    assert selection_fit(report, {"T2"}) == 100.0                         # changed, not held back
    assert bt.split_fit(report["detailed_results"], {"T1"}) == (0.0, 100.0)


def test_tested_sources_do_not_count_against_the_source_share(tmp_path):
    net = _net(tmp_path)
    nodes = [{"id": "MOC1", "type": "GENE"}, {"id": "SMXL", "type": "PROTEIN_COMPLEX", "members": ["D53", "SMXL6"]},
             {"id": "Nitrogen", "type": "ENVIRONMENT"}, {"id": "Tiller_Number", "type": "PHENOTYPE"}]
    assert bt.tested_nodes(str(net), nodes) == {"MOC1", "SMXL"}          # D53 is a member of SMXL
    data = net / "data" / "perturbation_dataset.json"
    d = json.loads(data.read_text())
    d["perturbations"].append({"id": "T900", "g": "Nitrogen", "pt": "treatment", "ed": "up", "sp": "x", "d": "x", "qt": "x"})
    data.write_text(json.dumps(d))
    assert "Nitrogen" in bt.tested_nodes(str(net), nodes)
    (net / "data" / "holdout.json").write_text(json.dumps({"held_out": ["T900"]}))
    assert "Nitrogen" not in bt.tested_nodes(str(net), nodes)            # held-back tests do not count


def test_a_condition_at_the_wild_type_level_is_encoded_as_wild_type():
    net = {"nodes": [{"id": "GHD7", "ty": "G"}, {"id": "Photoperiod", "ty": "E", "wt": ["Long_Day"]},
                     {"id": "Nitrogen", "ty": "E"}, {"id": "Days_To_Heading", "ty": "P"}]}
    k2n, comp, genes = bt.node_keys(net)
    wt = bt.wild_type_conditions(net)
    enc = lambda g, pt: bt.encode({"g": g, "pt": pt}, k2n, comp, genes, wt)[0]   # noqa: E731
    assert enc("GHD7 oe + Long_Day", "combined") == {"m": {"Photoperiod": 1.0, "GHD7": 2.0}, "exo": {},
                                                    "cb": "WT", "bm": {}}
    # a treatment under the wild-type condition keeps cb WT: a condition baseline would hold the treatment
    net["nodes"].append({"id": "GA", "ty": "H"})
    k2n, comp, genes = bt.node_keys(net)
    assert bt.encode({"g": "GA + Long_Day", "pt": "treatment"}, k2n, comp, genes, wt)[0] == {
        "m": {"Photoperiod": 1.0}, "exo": {"GA": 1.0}, "cb": "WT", "bm": {}}
    assert enc("GHD7 ko + Long day", "combined")["m"] == {"Photoperiod": 1.0, "GHD7": 0.0}
    assert enc("GHD7 ko + Nitrogen + Long_Day", "combined")["exo"] == {"Nitrogen": 1.0}
    assert enc("GHD7 ko + Short_Day", "combined") is None              # another level: Step 3 encodes it
    assert enc("GHD7", "knockout") == {"m": {"GHD7": 0.0}, "exo": {}, "cb": "WT", "bm": {}}


def test_a_wild_type_condition_does_not_hide_a_duplicate():
    from validation_common import encoding_key
    plain = {"m": {"OsELF3": 0.0}, "exo": {}, "cb": "WT", "ed": "up"}
    at_wt = {"m": {"OsELF3": 0.0, "Photoperiod": 1.0}, "exo": {}, "cb": "WT", "ed": "up"}
    short = {"m": {"OsELF3": 0.0, "Photoperiod": 0.5}, "exo": {}, "cb": "condition", "ed": "up"}
    assert encoding_key(plain) == encoding_key(at_wt) != encoding_key(short)


def test_parameter_selection_excludes_unsupported_and_never_uses_holdout_fallback():
    from validation_common import selection_fit
    report = {"metrics":{"overall_accuracy":66.7},"detailed_results":[
        {"test_id":"T1","expected_direction":"increased","correct":True},
        {"test_id":"T2","expected_direction":"increased","correct":False},
        {"test_id":"T3","expected_direction":"decreased","correct":True}
    ]}
    assert selection_fit(report, {"T3"}, {"T2"}) == 100.0
    import pytest
    with pytest.raises(ValueError, match="No eligible visible"):
        selection_fit(report, {"T1","T3"}, {"T2"})
