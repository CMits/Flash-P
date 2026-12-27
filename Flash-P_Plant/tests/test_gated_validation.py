"""The ODE validator applies network gates (spec 2026-11-03 §4–§8): resolved and skipped gates
are reported, and the ungated score sits beside the gated one."""
import csv
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Agent" / "shared"))

import best_model  # noqa: E402
from ode_validator import validate_network  # noqa: E402

GATE = {"gid": "G001", "n": "G", "e": "Photoperiod", "on": "Short_Day", "ev": "pair", "d": "10.1111/t",
        "tests": ["T1", "T2"]}


def _row(tid, g, pt, m, cb, ed, exo=None):
    return {"id": tid, "g": g, "pt": pt, "ed": ed, "ng": sorted(m), "m": m, "exo": exo or {}, "cb": cb,
            "rt": "em", "d": "10.1111/t", "sp": "Oryza sativa"}


TESTS = [_row("T1", "G ko", "ko", {"G": 0.0}, "WT", "nc"),
         _row("T2", "G ko + Short_Day", "cmb", {"G": 0.0, "Photoperiod": 0.5}, "condition", "dn")]


def make_net(tmp_path, gates=None, tests=None):
    net = tmp_path / "Net_Osa__trim_20261103-0000"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    meta = {"flash_p_version": "test", "phenotype": "P", "species": "Oryza sativa", "created": "2026-11-03"}
    network = {"metadata": {**meta, "phenotype_node": "P"},
               "nodes": [{"id": "Photoperiod", "ty": "E", "src": True, "wt": ["Long_Day"]},
                         {"id": "G", "ty": "G", "src": True}, {"id": "P", "ty": "P", "src": False}],
               "edges": [{"s": "Photoperiod", "t": "P", "x": 1, "eid": "E001", "d": "10.1111/t"},
                         {"s": "G", "t": "P", "x": 1, "eid": "E002", "d": "10.1111/t"}]}
    if gates is not None:
        network["gates"] = gates
    (net / "network" / "network.json").write_text(json.dumps(network))
    eqs = [{"n": "Photoperiod", "ty": "E", "src": True, "a": [], "inh": [], "f": ""},
           {"n": "G", "ty": "G", "src": True, "a": [], "inh": [], "f": ""},
           {"n": "P", "ty": "P", "src": False, "a": ["Photoperiod", "G"], "inh": [], "f": ""}]
    (net / "network" / "algebraic_equations.json").write_text(json.dumps({"metadata": meta, "equations": eqs}))
    (net / "data" / "reconciled_perturbation_dataset.json").write_text(json.dumps(
        {"metadata": {**meta, "phenotype_node": "P"}, "perturbations": tests or TESTS}))
    return net


def rows_of(rep):
    return {r["test_id"]: r for r in rep["detailed_results"]}


def test_gates_fix_the_no_change_half_and_are_reported(tmp_path):
    rep = validate_network(str(make_net(tmp_path, gates=[GATE])), K=1.0, n=1)
    rows = rows_of(rep)
    assert rows["T1"]["correct"] and rows["T2"]["correct"]
    assert rows["T1"]["correct_ungated"] is False and rows["T2"]["correct_ungated"] is True
    applied = rep["gates"]["applied"][0]
    assert (applied["gid"], applied["open_value"], applied["closed_value"]) == ("G001", 0.5, 1.0)
    assert rep["gates"]["model_supports_gates"] is True
    assert rep["ungated_metrics"]["unchanged_total"] == 1 and rep["ungated_metrics"]["unchanged_correct"] == 0


def test_network_without_gates_reports_as_before(tmp_path):
    rep = validate_network(str(make_net(tmp_path)), K=1.0, n=1, csv_export=True)
    assert "gates" not in rep and "ungated_metrics" not in rep
    assert all("correct_ungated" not in r for r in rep["detailed_results"])
    header = next(csv.reader((tmp_path / "Net_Osa__trim_20261103-0000/validation/ode_validation_results.csv").open()))
    assert "correct_ungated" not in header


def test_csv_gains_ungated_columns_with_gates(tmp_path):
    net = make_net(tmp_path, gates=[GATE])
    validate_network(str(net), K=1.0, n=1, csv_export=True)
    rows = list(csv.DictReader((net / "validation" / "ode_validation_results.csv").open()))
    assert {r["test_id"]: r["correct_ungated"] for r in rows} == {"T1": "False", "T2": "True"}


def test_unresolvable_gate_is_skipped_not_fatal(tmp_path):
    rep = validate_network(str(make_net(tmp_path, gates=[{**GATE, "n": "Missing"}])), K=1.0, n=1)
    assert rep["gates"]["applied"] == [] and "Missing" in rep["gates"]["skipped"][0]["reason"]
    assert rows_of(rep)["T1"]["correct"] is False and "ungated_metrics" not in rep


def test_condition_baseline_shares_the_gate_state(tmp_path):
    gated = rows_of(validate_network(str(make_net(tmp_path / "a", gates=[GATE])), K=1.0, n=1))
    plain = rows_of(validate_network(str(make_net(tmp_path / "b")), K=1.0, n=1))
    assert abs(gated["T2"]["ratio"] - plain["T2"]["ratio"]) < 1e-9


def test_hill_model_reports_gates_not_applied(tmp_path):
    rep = validate_network(str(make_net(tmp_path, gates=[GATE])), K=1.0, n=1, variant={"model": "hill"})
    assert rep["gates"]["model_supports_gates"] is False and "ungated_metrics" not in rep


def test_iteration_reads_gates_from_its_snapshot(tmp_path):
    net = make_net(tmp_path)                                  # baseline has no gates
    it = net / "refinement" / "iteration_1"
    it.mkdir(parents=True)
    snap = json.loads((net / "network" / "network.json").read_text())
    snap["gates"] = [GATE]
    (it / "network_snapshot.json").write_text(json.dumps(snap))
    shutil.copy(net / "network" / "algebraic_equations.json", it / "equations_snapshot.json")
    shutil.copy(net / "data" / "reconciled_perturbation_dataset.json", it / "reconciled_perturbation_dataset_snapshot.json")
    rep = validate_network(str(net), K=1.0, n=1, paths=best_model.iteration_paths(net, 1))
    assert rep["gates"]["applied"][0]["gid"] == "G001" and rows_of(rep)["T1"]["correct"]


def test_gate_covering_no_equation_edges_is_skipped_not_fatal(tmp_path):
    net = make_net(tmp_path, gates=[GATE])
    eq_path = net / "network" / "algebraic_equations.json"
    eqs = json.loads(eq_path.read_text())
    eqs["equations"] = [e for e in eqs["equations"] if e["n"] != "G"]       # G regulates P but has no equation
    eq_path.write_text(json.dumps(eqs))
    rep = validate_network(str(net), K=1.0, n=1)
    assert rep["gates"]["applied"] == [] and "covers no edges" in rep["gates"]["skipped"][0]["reason"]
