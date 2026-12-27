"""Tests compared with themselves. A test whose baseline, as the validators build it, is its own perturbed state
(validation_common.simulation_key) is "no change" under any network: a rescue by a second mutation encoded as a
mutant comparison without a treatment, a mutant under a changed condition compared with itself, an epistasis test
without a baseline mutant, a test with nothing encoded. The validators leave such tests out of scoring and list
them (metrics.self_baseline_tests); encoding_checklist.py flags them (self_baseline) for Step 3. One kind has a
single reading and is repaired by the loader instead: a treatment compared with no treatment under a condition
held in m (cb condition, no gene perturbed, no be) keeps the condition and drops the treatment from its baseline.
Motivation: 124 of 9,617 tests in 25 of 66 development runs (runs/ta/encoding_scan, 2026-10-28), 87 of the 112
scored wrong."""
import json
import subprocess
import sys

import pytest

import encoding_checklist as ec
import export_supplementary as ex
import best_model
import light_io
import validation_common as vc

PEA = "Bud_Outgrowth_In_Pea"
RESULTS = {"flashp_validator.py": "script_validation_results.json",
           "ode_validator.py": "ode_validation_results.json",
           "rwr_validator.py": "rwr_validation_results.json"}


def _pert(tid, m=None, exo=None, cb="WT", bm=None, be=None, ed="increased"):
    return vc.Perturbation(test_id=tid, gene="A", network_gene="A", perturbation_type="knockout",
                           gene_modifiers=m if m is not None else {"A": 0.0}, exogenous_supply=exo or {},
                           expected_direction=ed, phenotype_node="P", comparison_baseline=cb,
                           in_network=True, baseline_modifiers=bm or {}, baseline_exogenous=be or {})


def test_self_baseline_is_a_test_simulated_against_itself():
    cases = {
        "two mutants, no treatment": (_pert("a", m={"A": 0.0, "B": 0.0}, cb="mutant"), True),
        "mutant + treatment": (_pert("b", m={"A": 0.0}, exo={"GA": 1.0}, cb="mutant"), False),
        "epistasis without bm": (_pert("c", m={"A": 0.0, "B": 0.0}, cb="epistasis"), True),
        "epistasis with bm": (_pert("d", m={"A": 0.0, "B": 0.0}, cb="epistasis", bm={"A": 0.0}), False),
        "nothing encoded": (_pert("e", m={}), True),
        "single knockout vs WT": (_pert("f"), False),
        "condition, treatment kept in the baseline": (_pert("g", m={"Chill": 0.5}, exo={"GA": 1.0}, cb="condition",
                                                            bm={"Chill": 0.5}, be={"GA": 1.0}), True),
        "mutant vs WT under a condition": (_pert("h", m={"A": 0.0}, exo={"N": 1.0}, cb="condition", be={"N": 1.0}),
                                           False),
    }
    for name, (p, expected) in cases.items():
        assert vc.self_baseline(p) is expected, name


def test_split_self_baseline_keeps_order_and_lists_ids():
    perts = [_pert("T1"), _pert("T2", m={"A": 0.0, "B": 2.0}, cb="mutant"), _pert("T3", m={"B": 2.0}),
             _pert("T4", m={})]
    keep, ids = vc.split_self_baseline(perts)
    assert [p.test_id for p in keep] == ["T1", "T3"] and ids == ["T2", "T4"]


def _load(tmp_path, test, env=("Chill",)):
    p = tmp_path / "reconciled_perturbation_dataset.json"
    p.write_text(json.dumps({"metadata": {"phenotype_node": "P"}, "perturbations": [
        {"id": "T1", "g": "x", "pt": "treatment", "ed": "up", **test}]}))
    return vc.load_perturbations(str(p), env)[0]


def test_treatment_under_a_condition_in_m_drops_the_treatment_from_the_baseline(tmp_path):
    p = _load(tmp_path, {"m": {"Chill": 0.5}, "exo": {"GA": 1.0}, "cb": "condition"})
    assert p.baseline_exogenous == {} and p.baseline_modifiers == {"Chill": 0.5} and not vc.self_baseline(p)
    # unchanged: a gene perturbed (mutant vs WT under the supplied condition), an explicit be, no environment nodes
    assert _load(tmp_path, {"m": {"A": 0.0}, "exo": {"N": 1.0}, "cb": "condition"}).baseline_exogenous == {"N": 1.0}
    assert _load(tmp_path, {"m": {"Chill": 0.5}, "exo": {"GA": 1.0, "Na": 1.0}, "cb": "condition",
                            "be": {"Na": 1.0}}).baseline_exogenous == {"Na": 1.0}
    q = _load(tmp_path, {"m": {"Chill": 0.5}, "exo": {"GA": 1.0}, "cb": "condition"}, env=())
    assert q.baseline_exogenous == {"GA": 1.0}        # without environment nodes Chill reads as a gene: no repair


def _run(shared_dir, script, net):
    proc = subprocess.run([sys.executable, str(shared_dir / script), str(net)],
                          cwd=str(net.parent), capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return proc, json.loads((net / "validation" / RESULTS[script]).read_text())


def _add_self_baseline_test(net):
    path = net / "data" / "reconciled_perturbation_dataset.json"
    data = json.loads(path.read_text())
    t001 = next(t for t in data["perturbations"] if t["id"] == "T001")
    gene = next(iter(t001["m"]))
    data["perturbations"].append({"id": "T901", "g": f"{gene} rescue", "pt": "rescue", "ed": "dn",
                                  "m": {gene: 0.0}, "exo": {}, "cb": "mutant", "d": t001.get("d", "10.1/x")})
    path.write_text(json.dumps(data, indent=2))
    return path


@pytest.mark.parametrize("script", sorted(RESULTS))
def test_validators_leave_self_baseline_tests_out_and_list_them(shared_dir, net_copy, script):
    net = net_copy(PEA)
    _, base = _run(shared_dir, script, net)
    assert base["metrics"]["self_baseline_tests"] == []
    _add_self_baseline_test(net)
    proc, rep = _run(shared_dir, script, net)
    assert rep["metrics"]["self_baseline_tests"] == ["T901"]
    assert "T901" not in {r["test_id"] for r in rep["detailed_results"]}
    assert rep["summary"]["tested"] == base["summary"]["tested"]
    assert "T901" in proc.stdout


def test_checklist_flags_self_baseline(shared_dir, net_copy):
    net = net_copy(PEA)
    path = _add_self_baseline_test(net)
    proc = subprocess.run([sys.executable, str(shared_dir / "encoding_checklist.py"), str(net)],
                          cwd=str(net.parent), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    tests = {t["id"]: t for t in light_io.read_raw(str(path), "reconciled")["perturbations"]}
    assert "self_baseline" in tests["T901"].get("fl", []) and "self_baseline" not in (tests["T001"].get("fl") or [])
    assert "self_baseline: 1 (T901)" in proc.stdout
    assert ec._is_script_flag("self_baseline")


def test_export_counts_self_baseline_tests_skipped(shared_dir, net_copy):
    net = net_copy(PEA)
    paths = best_model.best_model(net)                     # the export reads the best model (here iteration_1)
    data = json.loads(paths.tests.read_text())
    gene = next(iter(data["perturbations"][0]["m"]))
    data["perturbations"].append({"id": "T901", "g": f"{gene} rescue", "pt": "rescue", "ed": "dn",
                                  "m": {gene: 0.0}, "exo": {}, "cb": "mutant", "d": "10.1/x"})
    paths.tests.write_text(json.dumps(data, indent=2))
    it = paths.label.split("_")[-1]
    proc = subprocess.run([sys.executable, str(shared_dir / "flashp_validator.py"), str(net), "--iteration", it],
                          cwd=str(net.parent), capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert "self_baseline_tests_skipped" in ex.FIT_COLUMNS
    assert ex.fit_columns(net, method="Algebraic")["self_baseline_tests_skipped"] == 1
