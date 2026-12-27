"""Tests the model cannot be asked to fit. (1) Conflicting sets: tests with identical simulations
but different observed directions get the same prediction from any network, so the validators
leave them out of scoring and list them (metrics.conflicting_tests). (2) out_of_scope:<reason>,
a PERTURBATION judgement flag set before any prediction: export reports fit_in_scope beside the
reported fit. Motivation: analysis/wiring (9 of 92 changed-test misfits in such sets; 20-30 more
outside what fixed-sign equations represent)."""
import json
import subprocess
import sys

import pytest

import best_model
import export_supplementary as ex
import light_io
import validation_common as vc

PEA = "Bud_Outgrowth_In_Pea"
RESULTS = {"flashp_validator.py": "script_validation_results.json",
           "ode_validator.py": "ode_validation_results.json",
           "rwr_validator.py": "rwr_validation_results.json"}


def _pert(tid, ed, m=None, exo=None, cb="WT", bm=None):
    return vc.Perturbation(test_id=tid, gene="A", network_gene="A", perturbation_type="knockout",
                           gene_modifiers=m if m is not None else {"A": 0.0}, exogenous_supply=exo or {},
                           expected_direction=ed, phenotype_node="P", comparison_baseline=cb,
                           in_network=True, baseline_modifiers=bm or {})


def test_conflicting_sets_are_tests_with_one_simulation_and_several_directions():
    perts = [_pert("T001", "increased"), _pert("T002", "decreased"),
             _pert("T003", "increased", m={"A": 0.0, "Light": 1.0}),   # a modifier of 1.0 changes nothing
             _pert("T004", "increased", m={"B": 2.0}), _pert("T005", "increased", m={"B": 2.0}),  # agree
             _pert("T006", "unchanged", m={"A": 0.0, "Salt": 0.5}, cb="condition", bm={"Salt": 0.5}),
             _pert("T007", "increased", m={"A": 0.0}, cb="mutant")]    # against the mutant: no change simulated
    keep, sets = vc.split_conflicts(perts)
    assert [p.test_id for p in keep] == ["T004", "T005", "T006", "T007"]
    assert sets == [{"tests": ["T001", "T002", "T003"],
                     "directions": {"T001": "increased", "T002": "decreased", "T003": "increased"}}]
    assert vc.simulation_key(perts[0]) == vc.simulation_key(perts[2]) != vc.simulation_key(perts[5])


def _run(shared_dir, script, net):
    proc = subprocess.run([sys.executable, str(shared_dir / script), str(net)],
                          cwd=str(net.parent), capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return proc, json.loads((net / "validation" / RESULTS[script]).read_text())


@pytest.mark.parametrize("script", sorted(RESULTS))
def test_validators_leave_a_conflicting_set_out_and_list_it(shared_dir, net_copy, script):
    net = net_copy(PEA)
    _, base = _run(shared_dir, script, net)
    assert base["metrics"]["conflicting_tests"] == []
    path = net / "data" / "reconciled_perturbation_dataset.json"
    data = json.loads(path.read_text())
    t001 = next(t for t in data["perturbations"] if t["id"] == "T001")
    other = "dn" if t001["ed"] != "dn" else "up"
    data["perturbations"].append(dict(t001, id="T900", ed=other))
    path.write_text(json.dumps(data, indent=2))
    proc, rep = _run(shared_dir, script, net)
    perts = vc.load_perturbations(str(path))
    key = vc.simulation_key(next(p for p in perts if p.test_id == "T001"))
    same = [p.test_id for p in perts if vc.simulation_key(p) == key]   # T001, the fixture's own repeats, T900
    assert [c["tests"] for c in rep["metrics"]["conflicting_tests"]] == [same]
    assert not set(same) & {r["test_id"] for r in rep["detailed_results"]}
    assert rep["summary"]["tested"] == base["summary"]["tested"] - (len(same) - 1)
    assert "T900" in proc.stdout


def test_export_reports_fit_in_scope_beside_the_reported_fit(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    paths = best_model.best_model(net)
    detailed = best_model.results_in(paths.results_dir)["Algebraic"]["detailed_results"]
    changed = [r for r in detailed if r["expected_direction"] != "unchanged"]
    misfits = [r["test_id"] for r in changed if not r["correct"]][:2]
    assert len(misfits) == 2
    raw = light_io.read_raw(str(paths.tests), "reconciled")
    for t in raw["perturbations"]:
        if t["id"] in misfits:
            t["fl"] = ["out_of_scope:condition_switch"]
    paths.tests.write_text(json.dumps(raw, indent=2))
    fit = ex.fit_columns(net, method="Algebraic")
    rest = [r for r in changed if r["test_id"] not in misfits]
    assert fit["tests_out_of_scope"] == 2
    assert fit["fit_in_scope"] == round(100.0 * sum(r["correct"] for r in rest) / len(rest), 1)
    assert fit["conflicting_tests_skipped"] == 0
    assert ex._is_warning_flag("out_of_scope:tissue_roles")
    assert {"fit_in_scope", "tests_out_of_scope", "conflicting_tests_skipped"} <= set(ex.FIT_COLUMNS)
