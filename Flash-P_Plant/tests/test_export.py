"""Task 10: export — Tables S1-S5 through light_io (X1-X3), fit columns, 'fit' headers,
minor fixes, Cytoscape evidence attribute (X5), provenance manifest (N4), Studio counts."""

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

import best_model
import export_supplementary as ex
import light_io
from provenance.resolve import normalise_status


def _rows(path: Path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _header(path: Path):
    with open(path, newline="", encoding="utf-8") as f:
        return next(csv.reader(f))


@pytest.fixture
def exported(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    r = subprocess.run([sys.executable, str(shared_dir / "export_supplementary.py"), str(net)],
                       capture_output=True, text=True, cwd=str(net))
    assert r.returncode == 0 and "Traceback" not in r.stderr, r.stderr
    return net


# --------------------------------------------------------------------------- X1-X3
def test_s1_has_doi_verification_types(exported):
    rows = _rows(exported / "supplementary" / "Table_S1_edges.csv")
    curated = light_io.load(str(exported / "data" / "curated_edges.json"))["edges"]
    assert len(rows) == len(curated) > 0
    n_with_doi = sum(1 for e in curated if light_io.get_doi(e))
    assert n_with_doi > 0 and sum(1 for r in rows if r["doi"]) == n_with_doi
    assert {r["verification"] for r in rows} <= {"co-mentioned", "substituted", "ungrounded"}
    assert all(r["verification"] for r in rows)
    assert all(r["source_type"] and r["target_type"] for r in rows)
    assert "flags" in rows[0]
    assert sum(1 for r in rows if r["evidence_sentence"]) > 0


def test_s2_has_doi_and_verification(exported):
    rows = _rows(exported / "supplementary" / "Table_S2_perturbations.csv")
    assert rows and sum(1 for r in rows if r["doi"]) > 0
    assert all(r["verification"] in ("co-mentioned", "substituted", "ungrounded") for r in rows)
    assert all(r["expected_direction"] in ("increased", "decreased", "unchanged") for r in rows)


def test_s3_reconciled_rows_are_not_blank(exported):
    rows = _rows(exported / "supplementary" / "Table_S3_reconciled_perturbations.csv")
    recon = light_io.load(str(best_model.best_model(exported).tests))     # the reported model's tests
    assert len(rows) == len(recon["perturbations"]) > 0
    for col in ("network_gene", "gene_modifiers", "reconciliation_type", "doi",
                "flags", "species", "original_expected_direction"):
        assert col in rows[0]
    assert all(r["test_id"] and r["reconciliation_type"] and r["expected_direction"] for r in rows)
    assert all(r["network_gene"] and r["doi"] for r in rows)


def test_s4_s5_equation_rows_are_not_blank(exported):
    for name in ("Table_S4_algebraic_equations.csv", "Table_S5_ode_equations.csv"):
        rows = _rows(exported / "supplementary" / name)
        assert rows, name
        assert all(r["node"] and r["formula"] and r["node_type"] for r in rows), name


def test_s3_carries_new_reconciled_fields(net_copy, tmp_path):
    net = net_copy("Stay_Green_In_Sorghum")
    p = net / "data" / "reconciled_perturbation_dataset.json"
    raw = light_io.read_raw(str(p), "reconciled")
    t0 = raw["perturbations"][0]
    t0.update({"sp": "Sorghum bicolor", "ed0": "dn", "fl": ["opposite_class_cue"]})
    p.write_text(json.dumps(raw), encoding="utf-8")
    out = tmp_path / "s3.csv"
    ex.export_reconciled(light_io.load(str(p)), out, net)
    r0 = _rows(out)[0]
    assert r0["species"] == "Sorghum bicolor"
    assert r0["original_expected_direction"] == "decreased"
    assert "opposite_class_cue" in r0["flags"].split(";")


# --------------------------------------------------------------------------- fit columns
def test_fit_headers_and_columns_present(exported):
    sup = exported / "supplementary"
    summary = _header(sup / "Fig_Data" / "network_summary.csv")
    s8 = _header(sup / "Table_S8_method_comparison.csv")
    for col in ex.FIT_COLUMNS:
        assert col in summary and col in s8, col
    assert {"algebraic_fit", "ode_fit", "rwr_fit"} <= set(summary)
    assert "fit" in s8 and "easy_fit" in s8
    for header in (summary, s8, _header(sup / "Table_S9_stratified_results.csv"),
                   _header(sup / "Fig_Data" / "accuracy_summary.csv")):
        assert not any("acc" in h for h in header), header


def test_fit_values_stay_green(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    fit = ex.fit_columns(net)
    assert fit["fit_pre_refinement"] == 92.8      # refinement/iteration_0, the reported method (ODE)
    assert fit["fit_post_refinement"] == 95.9     # best iteration (1), the ODE
    assert fit["fit_algebraic_fixed"] == 81.4
    assert fit["fit_best_of_three"] == 100.0
    # Sorghum's refinement relabelled T101-T103 dn -> up without keeping ed0; structure check 8
    # finds them against iteration_0, and export uses the same definition
    # (best_model.relabels_and_removals). No test was removed or excluded.
    assert fit["tests_relabelled"] == 3
    assert fit["tests_removed"] == 0 and fit["tests_excluded"] == 0
    # The ODE fits 93 of 97 tests; scored against the original labels (dn) the three
    # relabelled tests, predicted up, are wrong: 90 / 97 = 92.8%.
    assert fit["fit_original_labels"] == round(100.0 * 90 / 97, 1) == 92.8
    ev = json.loads((net / "data" / "evidence.json").read_text(encoding="utf-8"))
    statuses = [normalise_status(r.get("verification", "")) for r in ev["edges"] + ev["perturbations"]]
    assert fit["evidence_co_mentioned"] == statuses.count("co-mentioned")
    assert fit["evidence_substituted"] == statuses.count("substituted")
    assert fit["evidence_ungrounded"] == statuses.count("ungrounded")


def test_fit_pre_falls_back_to_validation(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")          # has iteration_1 but no iteration_0
    fit = ex.fit_columns(net)
    assert fit["fit_pre_refinement"] == 98.5
    assert fit["fit_post_refinement"] == 98.5


def test_fit_reconciled_derived_columns(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    it1 = json.loads((net / "refinement" / "iteration_1" / "algebraic_validation_results.json")
                     .read_text(encoding="utf-8"))
    failing = {r["test_id"] for r in it1["detailed_results"] if not r["correct"]}
    assert failing

    # Refinement's labels and flags live in the best iteration's tests, not data/ (R14).
    p = best_model.best_model(net).tests
    raw = light_io.read_raw(str(p), "reconciled")
    tests = raw["perturbations"]
    tests[0]["ed0"] = "dn" if tests[0]["ed"] == "up" else "up"
    target_ids = {t["id"] for t in tests[:10]}
    for t in tests:
        if t["id"] in failing:
            t["fl"] = ["opposite_class_cue"]
        if t["id"] in target_ids:
            t["sp"] = "sorghum BICOLOR"                 # case-insensitive match
    p.write_text(json.dumps(raw), encoding="utf-8")

    fit = ex.fit_columns(net, method="Algebraic")
    assert fit["tests_relabelled"] == 4            # T101-T103 (against iteration_0) + tests[0]
    assert fit["fit_excluding_flagged"] == 100.0
    assert fit["target_species_test_share"] == round(100.0 * 10 / len(tests), 1)
    rows = [r for r in it1["detailed_results"] if r["test_id"] in target_ids]
    assert fit["fit_target_species"] == round(100.0 * sum(r["correct"] for r in rows) / len(rows), 1)


def test_fit_metrics_propagate_and_exclusions_counted(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    vp = net / "refinement" / "iteration_1" / "ode_validation_results.json"
    d = json.loads(vp.read_text(encoding="utf-8"))
    d["metrics"].update({"fit_at_reference_threshold": 99.0, "direction_only_fit": 98.0})
    vp.write_text(json.dumps(d), encoding="utf-8")
    rp = net / "refinement" / "refinement_report.json"
    rep = json.loads(rp.read_text(encoding="utf-8"))
    rep["fixes_applied"].append({"iteration": 1, "action": "test_exclusion",
                                 "description": "T050 excluded", "reason": "no quote"})
    rp.write_text(json.dumps(rep), encoding="utf-8")
    fit = ex.fit_columns(net)
    assert fit["fit_at_0_05"] == 99.0 and fit["direction_only_fit"] == 98.0
    assert fit["tests_excluded"] == 1


# --------------------------------------------------------------------------- minor fixes
def test_method_comparison_accepts_dict(net_copy, tmp_path):
    net = net_copy("Bud_Outgrowth_In_Pea")
    mc = net / "validation" / "method_comparison.json"
    d = json.loads(mc.read_text(encoding="utf-8"))
    d["comparison"] = {e["method"]: {k: v for k, v in e.items() if k != "method"}
                       for e in d["comparison"]}
    mc.write_text(json.dumps(d), encoding="utf-8")
    out = tmp_path / "s8.csv"
    # validation/method_comparison.json describes the baseline (pea's best model is
    # iteration_1, whose parameters come from its own result files).
    ex.export_method_comparison(net, out, paths=best_model.baseline_paths(net))
    params = {r["method"]: r["parameters"] for r in _rows(out)}
    assert params["ODE"].startswith("K=")
    assert params["Algebraic"].startswith("fixed")


def test_dars_zero_is_a_score():
    assert ex._ranking_score({"dars": 0.0, "rigor_score": 9.0}) == 0.0
    assert ex._ranking_score({"dars": "", "rigor_score": 9.0}) == 9.0
    assert ex._ranking_score({}) == float("-inf")


def test_in_model_column(exported):
    rows = _rows(exported / "supplementary" / "Fig_Data" / "evidence_per_edge.csv")
    net = light_io.load(str(exported / "network" / "network.json"))
    pairs = {(e["source"], e["target"]) for e in net["edges"]}
    assert {r["in_model"] for r in rows} <= {"True", "False"}
    assert all((r["in_model"] == "True") == ((r["source"], r["target"]) in pairs) for r in rows)


# --------------------------------------------------------------------------- X5
def test_cytoscape_confidence_blank_and_evidence_populated(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    r = subprocess.run([sys.executable, str(shared_dir / "network_to_cytoscape.py"), str(net)],
                       capture_output=True, text=True, cwd=str(net))
    assert r.returncode == 0, r.stderr
    xml = (net / "network" / "cytoscape" / "network.graphml").read_text(encoding="utf-8")
    assert "MEDIUM" not in xml
    assert xml.count('<data key="edge_evidence">') > 0
    attrs = (net / "network" / "cytoscape" / "edge_attributes.txt").read_text(encoding="utf-8")
    assert "MEDIUM" not in attrs
    assert all(line.split("\t")[5].startswith("10.") for line in attrs.splitlines()[1:])


# --------------------------------------------------------------------------- N4
def test_provenance_refreshes_version_and_records_evidence(net_copy):
    import record_provenance
    from flashp_version import get_version
    net = net_copy("Bud_Outgrowth_In_Pea")
    manifest = net / "pipeline_manifest.json"
    m = json.loads(manifest.read_text(encoding="utf-8"))
    m["metadata"]["flash_p_version"] = "0.0.0-stale"
    manifest.write_text(json.dumps(m), encoding="utf-8")

    record_provenance.record_step(net, 1, "test-model")
    m = json.loads(manifest.read_text(encoding="utf-8"))
    assert m["metadata"]["flash_p_version"] == get_version()
    step1 = next(s for s in m["steps"] if s["step"] == 1)
    ev = next(o for o in step1["outputs"] if o["path"] == "data/evidence.json")
    assert ev["checksum_sha256"] == light_io.sha256_file(str(net / "data" / "evidence.json"))


# --------------------------------------------------------------------------- Studio
def test_studio_counts_network_edges_not_claims(net_copy):
    import network_to_studio
    net = net_copy("Bud_Outgrowth_In_Pea")
    counts = network_to_studio.network_edge_status_counts(net)
    n_net = len(light_io.load(str(net / "network" / "network.json"))["edges"])
    n_claims = len(json.loads((net / "data" / "evidence.json").read_text(encoding="utf-8"))["edges"])
    assert sum(counts.values()) == n_net != n_claims


# --------------------------------------------------------------------------- substitution
def test_substituted_edge_names_the_cited_paper_not_the_substitute(net_copy, shared_dir):
    """--apply keeps the cited DOI on the record, so a substituted edge's S1 row must not
    pair that DOI with the substitute's sentence or title; the substitute gets its own
    column."""
    import evidence_join
    net = net_copy("Bud_Outgrowth_In_Pea")
    cited, sub = "10.1000/cited", "10.1000/substitute"
    cur_path = net / "data" / "curated_edges.json"
    cur = light_io.load(str(cur_path))
    edge = cur["edges"][0]
    edge["doi"], edge["evidence"] = cited, [{"doi": cited}]
    light_io.dump_slim(str(cur_path), cur, "curated_edges")

    ev_path = net / "data" / "evidence.json"
    ev = json.loads(ev_path.read_text())
    row = next(r for r in ev["edges"] if r.get("eid") == edge["edge_id"])
    row.update({"verification": "substituted", "doi": sub, "previous_doi": cited,
                "evidence": "A sentence from the substitute paper."})
    ev["papers"][cited] = {"title": "The cited paper", "year": 2001}
    ev["papers"][sub] = {"title": "The substitute paper", "year": 1999}
    ev_path.write_text(json.dumps(ev))

    r = subprocess.run([sys.executable, str(shared_dir / "export_supplementary.py"), str(net)],
                       capture_output=True, text=True, cwd=str(net))
    assert r.returncode == 0, r.stderr
    s1 = _rows(net / "supplementary" / "Table_S1_edges.csv")
    out = next(x for x in s1 if x["source"] == edge["source"] and x["target"] == edge["target"]
               and x["doi"] == cited)
    assert out["verification"] == "substituted"
    assert out["substitute_doi"] == sub
    assert out["evidence_sentence"] == ""
    assert out["paper_title"] == "The cited paper"
    # an unsubstituted row keeps its sentence and has no substitute
    assert any(x["evidence_sentence"] and not x["substitute_doi"] for x in s1)

    # the join helpers, directly
    assert evidence_join.pick_record([{"doi": "10.1/x"}, row], cited) is row
    assert evidence_join.sentence_for(row, cited) == ""
    assert evidence_join.sentence_for(row, "") == "A sentence from the substitute paper."
    assert evidence_join.substitute_doi(row, cited) == sub
    assert evidence_join.substitute_doi(row, sub) == ""       # legacy: substitute applied


# --------------------------------------------------------------------------- Step 1 quote check
def _with_quotes(net):
    """Give the first edge and the first test evidence records a Step 1 quote outcome."""
    p = net / "data" / "evidence.json"
    ev = json.loads(p.read_text(encoding="utf-8"))
    recon = {t.get("id") for t in light_io.read_raw(
        str(net / "data" / "reconciled_perturbation_dataset.json"), "reconciled")["perturbations"]}
    e0 = ev["edges"][0]
    t0 = next(r for r in ev["perturbations"] if r["id"] in recon)     # so S3 has it too
    e0.update({"quote": "BRC1 suppresses bud outgrowth.", "quote_check": "found",
               "quote_direction_ok": False, "quote_locator": "abstract"})
    t0.update({"quote": "brc1 mutants branch more.", "quote_check": "absent"})
    p.write_text(json.dumps(ev), encoding="utf-8")
    return e0, t0


def test_s1_s2_s3_carry_the_step1_quote_check(net_copy, tmp_path):
    net = net_copy("Stay_Green_In_Sorghum")
    e0, t0 = _with_quotes(net)
    curated = light_io.load(str(net / "data" / "curated_edges.json"))
    ex.export_edges(curated, tmp_path / "s1.csv", net)
    s1 = _rows(tmp_path / "s1.csv")
    hit = [r for r in s1 if r["step1_quote"] == e0["quote"]]
    assert hit and hit[0]["quote_check"] == "found" and hit[0]["quote_direction_ok"] == "False"
    assert {"step1_quote", "quote_check", "quote_direction_ok"} <= set(s1[0])

    ex.export_perturbations(light_io.load(str(net / "data" / "perturbation_dataset.json")),
                            tmp_path / "s2.csv", net)
    s2 = {r["test_id"]: r for r in _rows(tmp_path / "s2.csv")}
    assert s2[t0["id"]]["step1_quote"] == t0["quote"]
    assert s2[t0["id"]]["quote_check"] == "absent" and s2[t0["id"]]["quote_direction_ok"] == ""

    ex.export_reconciled(light_io.load(str(net / "data" / "reconciled_perturbation_dataset.json")),
                         tmp_path / "s3.csv", net)
    s3 = {r["test_id"]: r for r in _rows(tmp_path / "s3.csv")}
    assert s3[t0["id"]]["quote_check"] == "absent" and "step1_quote" not in s3[t0["id"]]


def test_quote_columns_count_the_outcomes():
    ev = {"edges": [{"quote": "a", "quote_check": "found", "quote_direction_ok": False},
                    {"quote": "b", "quote_check": "absent"}, {"quote_check": ""}],
          "perturbations": [{"quote": "c", "quote_check": "unverifiable"},
                            {"quote": "d", "quote_check": "found", "quote_direction_ok": True}]}
    got = ex.quote_columns(ev)
    assert got == {"quote_found": 2, "quote_absent": 1, "quote_unverifiable": 1,
                   "quote_none": 1, "quote_direction_mismatch": 1}
    assert list(got) == ex.QUOTE_COLUMNS


def test_network_summary_has_the_quote_columns(exported):
    summary = _header(exported / "supplementary" / "Fig_Data" / "network_summary.csv")
    for col in ex.QUOTE_COLUMNS:
        assert col in summary, col
    s8 = _header(exported / "supplementary" / "Table_S8_method_comparison.csv")
    assert not set(ex.QUOTE_COLUMNS) & set(s8)          # per network, not per method


def test_summary_counts_reader_judgements(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    ev_path = net / "data" / "evidence.json"
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    cycle = ["supported", "partial", "contradicted", "unsupported", "quote_absent", "not_read"]
    rows = ev["edges"] + ev["perturbations"]
    for i, r in enumerate(rows):
        r["judgement"] = cycle[i % len(cycle)]
    ev_path.write_text(json.dumps(ev), encoding="utf-8")
    fit = ex.fit_columns(net)
    assert fit["evidence_supported"] == sum(1 for i in range(len(rows)) if i % 6 == 0)
    assert fit["evidence_contradicted"] == sum(1 for i in range(len(rows)) if i % 6 == 2)
    assert fit["evidence_script_settled"] == sum(1 for i in range(len(rows)) if i % 6 >= 4)
    assert sum(fit[f"evidence_{k}"] for k in ("supported", "partial", "contradicted", "unsupported",
                                              "script_settled")) == len(rows)


def test_s1_s2_carry_the_reader_judgement(net_copy, tmp_path):
    net = net_copy("Stay_Green_In_Sorghum")
    p = net / "data" / "evidence.json"
    ev = json.loads(p.read_text(encoding="utf-8"))
    e0, t0 = ev["edges"][0], ev["perturbations"][0]
    e0.update({"judgement": "contradicted", "judgement_reason": "the sentence reports the opposite sign"})
    t0.update({"judgement": "partial", "judgement_reason": "a related trait"})
    p.write_text(json.dumps(ev), encoding="utf-8")
    ex.export_edges(light_io.load(str(net / "data" / "curated_edges.json")), tmp_path / "s1.csv", net)
    s1 = _rows(tmp_path / "s1.csv")
    hit = [r for r in s1 if r["judgement"] == "contradicted"]
    assert len(hit) == 1 and hit[0]["judgement_reason"] == e0["judgement_reason"]
    ex.export_perturbations(light_io.load(str(net / "data" / "perturbation_dataset.json")),
                            tmp_path / "s2.csv", net)
    s2 = {r["test_id"]: r for r in _rows(tmp_path / "s2.csv")}
    assert s2[t0["id"]]["judgement"] == "partial"


def test_judgement_counts_blank_for_old_check_files(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")       # evidence.json from verify_evidence.py
    fit = ex.fit_columns(net)
    assert all(fit[f"evidence_{k}"] == "" for k in
               ("supported", "partial", "contradicted", "unsupported", "script_settled"))
