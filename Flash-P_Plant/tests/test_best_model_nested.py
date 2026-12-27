"""Plan 4 Task 1: the resolver reads the original pipeline's nested iteration layout
(iteration_N/{network,data,validation}/, iteration_0_baseline/) and says when a legacy
iteration's tests come from data/ (addendum §2 items 2 and 4)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import best_model as bm
import check_network_structure as cns

ROOT = Path(__file__).resolve().parent.parent
OLD_TOMATO = Path.home() / "Flash-P/Flash-P_Plant/Claude/networks/Lycopene_Content_In_Tomato"


def _write_results(folder: Path, fits: dict, names=None):
    folder.mkdir(parents=True, exist_ok=True)
    names = names or bm.ITERATION_RESULT_NAMES
    for method, fit in fits.items():
        (folder / names[method]).write_text(json.dumps({"metrics": {"overall_accuracy": fit}}))


def _nested_run(net: Path, best=1) -> Path:
    """iteration_0_baseline/ and iteration_1/, each with network/ and data/ subfolders;
    iteration_1's results at its root, iteration_0_baseline's in validation/."""
    ref = net / "refinement"
    for name in ("iteration_0_baseline", "iteration_1"):
        it = ref / name
        (it / bm.NESTED_NETWORK_DIR).mkdir(parents=True)
        (it / bm.NESTED_TESTS_DIR).mkdir()
        (it / bm.NESTED_NETWORK_DIR / bm.NETWORK_SNAPSHOT).write_text(
            json.dumps({"nodes": [], "edges": []}))
        (it / bm.NESTED_NETWORK_DIR / bm.EQUATIONS_SNAPSHOT).write_text("{}")
        (it / bm.NESTED_TESTS_DIR / bm.TESTS_SNAPSHOT).write_text(json.dumps({"perturbations": []}))
    _write_results(ref / "iteration_1", {"Algebraic": 80.0, "ODE": 85.0})
    _write_results(ref / "iteration_0_baseline" / bm.NESTED_RESULTS_DIR, {"Algebraic": 70.0},
                   names={"Algebraic": "script_validation_results.json"})
    if best is not None:
        (ref / "refinement_report.json").write_text(
            json.dumps({"metadata": {"best_iteration": best}}))
    return ref


def test_iteration_0_baseline_counts_as_iteration_0(tmp_path):
    _nested_run(tmp_path)
    assert bm.iteration_numbers(tmp_path) == [0, 1]
    assert bm.iteration_dir(tmp_path, 0).name == "iteration_0_baseline"
    assert bm.iteration_dir(tmp_path, 1).name == "iteration_1"
    assert bm.iteration_dir(tmp_path, 5).name == "iteration_5"      # not on disk: plain name


def test_a_nested_iteration_resolves_as_that_iteration(tmp_path):
    ref = _nested_run(tmp_path)
    p = bm.best_model(tmp_path)
    it1 = (ref / "iteration_1").resolve()
    assert p.iteration == 1 and p.results_dir == it1
    assert p.network == it1 / "network" / bm.NETWORK_SNAPSHOT
    assert p.equations == it1 / "network" / bm.EQUATIONS_SNAPSHOT
    assert p.tests == it1 / "data" / bm.TESTS_SNAPSHOT
    assert p.tests_from_baseline is False
    assert bm.refinement_ran(tmp_path)


def test_results_in_reads_a_nested_validation_folder(tmp_path):
    _nested_run(tmp_path)
    res = bm.results_in(bm.iteration_dir(tmp_path, 0))
    assert bm.fit_of(res["Algebraic"]) == 70.0


def test_best_iteration_without_a_report_ranks_nested_results(tmp_path):
    _nested_run(tmp_path, best=None)
    assert bm.best_iteration(tmp_path) == 1          # ODE 85 beats iteration_0_baseline's 70


def test_a_flat_snapshot_wins_over_a_nested_one(tmp_path):
    ref = _nested_run(tmp_path)
    flat = ref / "iteration_1" / bm.NETWORK_SNAPSHOT
    flat.write_text(json.dumps({"nodes": [], "edges": []}))
    assert bm.iteration_paths(tmp_path, 1).network == flat.resolve()


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores chmod")
def test_an_unreadable_iteration_folder_is_treated_as_absent(tmp_path):
    ref = _nested_run(tmp_path)
    locked = ref / "iteration_0_baseline" / bm.NESTED_TESTS_DIR
    locked.chmod(0)
    try:
        p0 = bm.iteration_paths(tmp_path, 0)           # must not raise PermissionError
        assert not bm._exists(p0.tests)
        changes = bm.relabels_and_removals(tmp_path, bm.best_model(tmp_path))
        assert changes.removed == [] and changes.relabels == {}
    finally:
        locked.chmod(0o755)


def test_a_legacy_iteration_without_tests_is_marked_tests_from_baseline(tmp_path):
    _write_results(tmp_path / "refinement" / "iteration_1", {"Algebraic": 90.0})
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "reconciled_perturbation_dataset.json").write_text(
        json.dumps({"perturbations": []}))
    p = bm.best_model(tmp_path)
    assert p.iteration == 1 and p.tests_from_baseline is True
    assert p.tests == (tmp_path / "data" / "reconciled_perturbation_dataset.json").resolve()
    assert bm.iteration_paths(tmp_path, 1).tests_from_baseline is False
    assert bm.TESTS_FROM_BASELINE_NOTE.format(label="iteration_1") == (
        "iteration_1 has no tests snapshot; tests read from "
        "data/reconciled_perturbation_dataset.json")


def test_structure_check_and_cli_print_the_note(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    (net / "refinement" / "iteration_1" / bm.TESTS_SNAPSHOT).unlink()
    note = bm.TESTS_FROM_BASELINE_NOTE.format(label="iteration_1")
    cns_run = subprocess.run(
        [sys.executable, "Agent/shared/check_network_structure.py", str(net), "--dry-run"],
        cwd=ROOT, capture_output=True, text=True)
    assert f"Note: {note}" in cns_run.stdout
    cli = subprocess.run([sys.executable, "Agent/shared/best_model.py", str(net)],
                         cwd=ROOT, capture_output=True, text=True)
    assert cli.returncode == 0 and f"note: {note}" in cli.stdout
    paths = bm.best_model(net)
    report = cns.audit_network(paths.network, net, paths)
    assert report["tests_from_baseline"] is True


def test_the_new_layout_is_unchanged(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    p = bm.best_model(net)
    assert p.iteration == 1 and p.tests_from_baseline is False
    assert p.network == (net / "refinement" / "iteration_1" / bm.NETWORK_SNAPSHOT).resolve()


@pytest.mark.skipif(not OLD_TOMATO.is_dir(), reason="original-pipeline tomato run not present")
def test_the_old_tomato_run_resolves_to_its_nested_iteration_2():
    """Read-only on ~/Flash-P: resolving never writes."""
    p = bm.best_model(OLD_TOMATO)
    assert p.iteration == 2 and p.tests_from_baseline is False
    assert p.network.as_posix().endswith("refinement/iteration_2/network/network_snapshot.json")
    assert p.tests.as_posix().endswith(
        "refinement/iteration_2/data/reconciled_perturbation_dataset_snapshot.json")
    assert len(bm.read_test_rows(p.tests)) == 80


OLD_FRUIT_FIRMNESS = Path.home() / "Flash-P/Flash-P_Plant/Claude/networks/Fruit_Firmness"


def _nested_network_json_run(net: Path, best=1) -> Path:
    """iteration_1/network/network.json + network/algebraic_equations.json (the full-file
    layout some original-pipeline runs kept instead of *_snapshot.json), results in
    iteration_1/validation/."""
    ref = net / "refinement"
    it = ref / "iteration_1"
    (it / bm.NESTED_NETWORK_DIR).mkdir(parents=True)
    (it / bm.NESTED_NETWORK_DIR / "network.json").write_text(json.dumps({"nodes": [], "edges": []}))
    (it / bm.NESTED_NETWORK_DIR / "algebraic_equations.json").write_text("{}")
    _write_results(it / bm.NESTED_RESULTS_DIR, {"Algebraic": 90.0},
                   names={"Algebraic": "script_validation_results.json"})
    if best is not None:
        (ref / "refinement_report.json").write_text(
            json.dumps({"metadata": {"best_iteration": best}}))
    return ref


def test_a_nested_network_json_iteration_resolves_as_that_iteration(tmp_path):
    ref = _nested_network_json_run(tmp_path)
    p = bm.best_model(tmp_path)
    it1 = (ref / "iteration_1").resolve()
    assert p.iteration == 1
    assert p.network == it1 / "network" / "network.json"
    assert p.equations == it1 / "network" / "algebraic_equations.json"
    assert p.network.exists() and p.equations.exists()
    assert bm.refinement_ran(tmp_path)


@pytest.mark.skipif(not OLD_FRUIT_FIRMNESS.is_dir(),
                    reason="original-pipeline Fruit_Firmness run not present")
def test_the_old_fruit_firmness_run_resolves_to_an_existing_network():
    """Read-only on ~/Flash-P: resolving never writes. Fruit_Firmness keeps each iteration
    as iteration_N/network/network.json + algebraic_equations.json (no *_snapshot.json),
    results in iteration_N/validation/."""
    p = bm.best_model(OLD_FRUIT_FIRMNESS)
    assert p.network.exists()
    assert p.network.as_posix().endswith("network/network.json")
    assert p.equations.exists()
