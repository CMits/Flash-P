"""Plan 3 Task 4 — a test flagged duplicate_of:<id> is scored once: the validators leave it
out and list it in metrics.duplicate_tests (not in skipped_tests). The validators never
compute duplicates themselves; they only read the flag."""
import json
import subprocess
import sys

import pytest

import validation_common as vc
from schemas.validation import ValidationResultsFile

PEA = "Bud_Outgrowth_In_Pea"
RESULTS = {"flashp_validator.py": "script_validation_results.json",
           "ode_validator.py": "ode_validation_results.json",
           "rwr_validator.py": "rwr_validation_results.json"}


def _pert(tid, flags=()):
    return vc.Perturbation(test_id=tid, gene="A", network_gene="A", perturbation_type="knockout",
                           gene_modifiers={"A": 0.0}, exogenous_supply={},
                           expected_direction="increased", phenotype_node="P",
                           comparison_baseline="WT", in_network=True, flags=list(flags))


def test_load_perturbations_reads_fl(tmp_path):
    path = tmp_path / "reconciled_perturbation_dataset.json"
    path.write_text(json.dumps({"metadata": {"phenotype_node": "P"}, "perturbations": [
        {"id": "T001", "g": "A", "pt": "ko", "ed": "up", "ng": ["A"], "m": {"A": 0.0}},
        {"id": "T002", "g": "A", "pt": "ko", "ed": "up", "ng": ["A"], "m": {"A": 0.0},
         "fl": ["duplicate_of:T001", "polarity_suspect"]}]}))
    perts = vc.load_perturbations(str(path))
    assert [p.flags for p in perts] == [[], ["duplicate_of:T001", "polarity_suspect"]]


def test_split_duplicates_keeps_order_and_lists_duplicates():
    perts = [_pert("T001"), _pert("T002", ["duplicate_of:T001"]), _pert("T003", ["twin:T001"]),
             _pert("T004", ["polarity_suspect", "duplicate_of:T001"]),
             _pert("T005", ["duplicate_of:T099"])]        # original not in the file: scored
    keep, dups = vc.split_duplicates(perts)
    assert [p.test_id for p in keep] == ["T001", "T003", "T005"]
    assert dups == ["T002", "T004"]


def test_metrics_and_report_carry_duplicate_tests():
    r = vc.TestResult(test_id="T001", gene="A", perturbation_type="knockout", gene_modifier=0.0,
                      wt_value=1.0, perturbed_value=2.0, comparison_baseline="WT",
                      comparison_baseline_value=1.0, ratio=2.0, log2_fold_change=1.0,
                      direction_threshold=0.01, predicted_direction="increased",
                      expected_direction="increased", correct=True, phenotype_node="P",
                      converged=True, iterations=3)
    assert vc.calculate_metrics([r])["duplicate_tests"] == []
    assert vc.calculate_metrics([r], duplicate_tests=["T002"])["duplicate_tests"] == ["T002"]
    rep = vc.build_validation_report(network_name="n", phenotype="p", species="s", method="Algebraic",
                                     parameters={}, results=[r], total_perturbations=2, skipped=0,
                                     duplicate_tests=["T002"])
    assert rep["metrics"]["duplicate_tests"] == ["T002"]
    assert rep["metrics"]["skipped_tests"] == []
    assert ValidationResultsFile.model_validate(rep).metrics.duplicate_tests == ["T002"]


def test_results_schema_defaults_duplicate_tests_to_empty(net_copy):
    net = net_copy(PEA)
    data = json.loads((net / "validation" / "script_validation_results.json").read_text())
    assert "duplicate_tests" not in data["metrics"]          # results written before Plan 3
    assert ValidationResultsFile.model_validate(data).metrics.duplicate_tests == []


def _run(shared_dir, script, net):
    proc = subprocess.run([sys.executable, str(shared_dir / script), str(net)],
                          cwd=str(net.parent), capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return proc, json.loads((net / "validation" / RESULTS[script]).read_text())


@pytest.mark.parametrize("script", sorted(RESULTS))
def test_duplicate_encoding_is_scored_once_and_listed(shared_dir, net_copy, script):
    net = net_copy(PEA)
    _, base = _run(shared_dir, script, net)
    assert base["metrics"]["duplicate_tests"] == []           # the fixtures carry no fl flags

    path = net / "data" / "reconciled_perturbation_dataset.json"
    data = json.loads(path.read_text())
    t001 = next(t for t in data["perturbations"] if t["id"] == "T001")
    data["perturbations"].append(dict(t001, id="T900", fl=["duplicate_of:T001"]))
    path.write_text(json.dumps(data, indent=2))

    proc, rep = _run(shared_dir, script, net)
    assert rep["metrics"]["duplicate_tests"] == ["T900"]
    assert "T900" not in rep["metrics"]["skipped_tests"]
    assert "T900" not in {r["test_id"] for r in rep["detailed_results"]}
    assert rep["summary"]["total_perturbations"] == base["summary"]["total_perturbations"] + 1
    assert rep["summary"]["tested"] == base["summary"]["tested"]
    same = {k: v for k, v in rep["metrics"].items() if k != "duplicate_tests"}
    assert same == {k: v for k, v in base["metrics"].items() if k != "duplicate_tests"}
    assert "T900" in proc.stdout


def test_checklist_then_validator_skips_exactly_the_flagged_duplicates(shared_dir, net_copy):
    net = net_copy(PEA)
    subprocess.run([sys.executable, str(shared_dir / "encoding_checklist.py"), str(net)],
                   check=True, capture_output=True, timeout=120)
    tests = json.loads((net / "data" / "reconciled_perturbation_dataset.json").read_text())
    flagged = [t["id"] for t in tests["perturbations"]
               if any(f.startswith("duplicate_of:") for f in t.get("fl", []))]
    assert flagged                                            # pea has repeated encodings
    _, rep = _run(shared_dir, "flashp_validator.py", net)
    assert rep["metrics"]["duplicate_tests"] == flagged
    assert set(flagged).isdisjoint(r["test_id"] for r in rep["detailed_results"])
