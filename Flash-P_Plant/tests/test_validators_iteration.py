"""Plan 3 Task 3 — the three validators read and write one refinement iteration
(`--iteration N`): inputs from refinement/iteration_N/ snapshots, every output there,
nothing outside it touched; without the flag, paths are unchanged."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import best_model

PEA = "Bud_Outgrowth_In_Pea"
N_KEPT = 12          # tests kept in the iteration snapshot, so its results are distinguishable

# script -> (algebraic/ODE/RWR results name inside iteration_N, extra outputs of --csv --full-state)
VALIDATORS = {
    "flashp_validator.py": ("algebraic_validation_results.json",
                            ("validation_results.csv", "steady_state_dump.json")),
    "ode_validator.py": ("ode_validation_results.json",
                         ("ode_validation_results.csv", "ode_steady_state_dump.json",
                          "ode_equations.json")),
    "rwr_validator.py": ("rwr_validation_results.json",
                         ("rwr_validation_results.csv", "rwr_steady_state_dump.json")),
}


def _run(shared_dir, script, args, cwd):
    return subprocess.run([sys.executable, str(shared_dir / script), *args],
                          cwd=str(cwd), capture_output=True, text=True, timeout=600)


def _make_iteration(net: Path, n: int, keep: int = N_KEPT) -> Path:
    """refinement/iteration_n/ with the three new-name snapshots of the baseline;
    the tests snapshot keeps only the first ``keep`` tests."""
    it = net / "refinement" / f"iteration_{n}"
    it.mkdir(parents=True)
    shutil.copy(net / "network" / "network.json", it / best_model.NETWORK_SNAPSHOT)
    shutil.copy(net / "network" / "algebraic_equations.json", it / best_model.EQUATIONS_SNAPSHOT)
    tests = json.loads((net / "data" / "reconciled_perturbation_dataset.json").read_text())
    tests["perturbations"] = tests["perturbations"][:keep]
    (it / best_model.TESTS_SNAPSHOT).write_text(json.dumps(tests, indent=2))
    return it


def _remove_baseline_inputs(net: Path) -> None:
    """A validator that still read network/ or data/ would now fail or find nothing."""
    for rel in ("network/network.json", "network/algebraic_equations.json",
                "data/reconciled_perturbation_dataset.json", "data/perturbation_dataset.json"):
        (net / rel).unlink()


def _tree(root: Path, skip: Path) -> dict:
    """sha256 of every file under root, except those under ``skip``."""
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and skip not in p.parents}


@pytest.mark.parametrize("script", sorted(VALIDATORS))
def test_iteration_reads_and_writes_only_inside_iteration(shared_dir, net_copy, script):
    net = net_copy(PEA)
    it = _make_iteration(net, 2)
    _remove_baseline_inputs(net)
    before = _tree(net, it)

    proc = _run(shared_dir, script, [str(net), "--iteration", "2", "--csv", "--full-state"], cwd=net.parent)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]

    assert _tree(net, it) == before, "nothing outside refinement/iteration_2/ may change"
    results_name, extras = VALIDATORS[script]
    report = json.loads((it / results_name).read_text())
    assert report["summary"]["total_perturbations"] == N_KEPT     # read the iteration's tests
    assert report["metrics"]["total"] <= N_KEPT
    for name in extras:
        assert (it / name).is_file(), name
    assert "iteration_2" in proc.stdout


BASELINE_RESULTS = {"flashp_validator.py": "script_validation_results.json",
                    "ode_validator.py": "ode_validation_results.json",
                    "rwr_validator.py": "rwr_validation_results.json"}


@pytest.mark.parametrize("script", sorted(VALIDATORS))
def test_iteration_equal_to_baseline_scores_identically(shared_dir, net_copy, script):
    """Only file handling changed: an iteration that is an exact copy of the
    baseline gives the same metrics and per-test results as the baseline run."""
    net = net_copy(PEA)
    it = _make_iteration(net, 2, keep=10_000)
    assert _run(shared_dir, script, [str(net)], cwd=net.parent).returncode == 0
    assert _run(shared_dir, script, [str(net), "--iteration", "2"], cwd=net.parent).returncode == 0
    base = json.loads((net / "validation" / BASELINE_RESULTS[script]).read_text())
    iter_ = json.loads((it / VALIDATORS[script][0]).read_text())
    assert iter_["metrics"] == base["metrics"]
    assert iter_["detailed_results"] == base["detailed_results"]


@pytest.mark.parametrize("script", ["ode_validator.py", "rwr_validator.py"])
def test_iteration_sensitivity_writes_inside_iteration(shared_dir, net_copy, script):
    net = net_copy(PEA)
    it = _make_iteration(net, 2, keep=6)
    before = _tree(net, it)
    proc = _run(shared_dir, script, [str(net), "--iteration", "2", "--sensitivity"], cwd=net.parent)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert _tree(net, it) == before
    stem = script.split("_")[0]
    assert (it / f"{stem}_sensitivity_results.json").is_file()
    # sensitivity mode writes the sweep's best report (no "summary" block); its
    # metrics count only the 6 snapshot tests
    assert json.loads((it / f"{stem}_validation_results.json").read_text())[
        "metrics"]["total"] <= 6


def test_iteration_reads_legacy_tests_snapshot_name(shared_dir, net_copy):
    """The pea fixture's iteration_1 names its tests reconciled_perturbation_dataset_AFTER.json."""
    net = net_copy(PEA)
    it = net / "refinement" / "iteration_1"
    assert (it / "reconciled_perturbation_dataset_AFTER.json").is_file()
    assert not (it / best_model.TESTS_SNAPSHOT).exists()
    out = it / "algebraic_validation_results.json"
    out.unlink()
    proc = _run(shared_dir, "flashp_validator.py", [str(net), "--iteration", "1"], cwd=net.parent)
    assert proc.returncode == 0, proc.stderr[-2000:]
    after = json.loads((it / "reconciled_perturbation_dataset_AFTER.json").read_text())
    assert json.loads(out.read_text())["summary"]["total_perturbations"] == len(after["perturbations"])


@pytest.mark.parametrize("script,missing", [
    ("flashp_validator.py", best_model.EQUATIONS_SNAPSHOT),
    ("ode_validator.py", best_model.EQUATIONS_SNAPSHOT),
    ("rwr_validator.py", best_model.NETWORK_SNAPSHOT),
    ("flashp_validator.py", best_model.TESTS_SNAPSHOT),
    ("rwr_validator.py", best_model.TESTS_SNAPSHOT),
])
def test_iteration_missing_snapshot_exits_1_and_keeps_results(shared_dir, net_copy, script, missing):
    net = net_copy(PEA)
    it = _make_iteration(net, 2)
    (it / missing).unlink()
    results = it / VALIDATORS[script][0]
    results.write_text('{"sentinel": true}')

    proc = _run(shared_dir, script, [str(net), "--iteration", "2"], cwd=net.parent)
    assert proc.returncode == 1
    assert missing in proc.stdout + proc.stderr
    assert results.read_text() == '{"sentinel": true}'


@pytest.mark.parametrize("script", sorted(VALIDATORS))
@pytest.mark.parametrize("args", [
    ["--all", "{parent}", "--iteration", "1"],
    ["{net}", "{net}", "--iteration", "1"],
    ["{net}", "--iteration", "one"],
    ["{net}", "--iteration"],
])
def test_iteration_usage_errors_exit_2(shared_dir, net_copy, script, args):
    net = net_copy(PEA)
    before = _tree(net, net / "no_such_dir")
    argv = [a.format(net=net, parent=net.parent) for a in args]
    proc = _run(shared_dir, script, argv, cwd=net.parent)
    assert proc.returncode == 2, proc.stdout[-1000:] + proc.stderr[-1000:]
    assert _tree(net, net / "no_such_dir") == before


@pytest.mark.parametrize("script", sorted(VALIDATORS))
def test_without_flag_refinement_is_untouched(shared_dir, net_copy, script):
    net = net_copy(PEA)
    before = _tree(net / "refinement", net / "no_such_dir")
    proc = _run(shared_dir, script, [str(net)], cwd=net.parent)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert _tree(net / "refinement", net / "no_such_dir") == before


def test_validate_network_paths_default_is_baseline(net_copy):
    import flashp_validator
    net = net_copy(PEA)
    default = flashp_validator.validate_network(str(net))
    explicit = flashp_validator.validate_network(str(net), paths=best_model.baseline_paths(net))
    assert default["metrics"] == explicit["metrics"]
    assert default["summary"] == explicit["summary"]
