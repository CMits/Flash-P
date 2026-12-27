"""Plan 3 Task 2: the best-model resolver (addendum §1.1, P2).

One function tells every consumer which network, equations, tests and results are the
reported model: the best refinement iteration if refinement ran, else the baseline."""

import json
import shutil
from pathlib import Path

import pytest

import best_model as bm


def _write_results(folder: Path, fits: dict, name_for=None, mcc=None):
    """Minimal validation-results files: {method: overall_accuracy}."""
    folder.mkdir(parents=True, exist_ok=True)
    names = name_for or bm.ITERATION_RESULT_NAMES
    for method, fit in fits.items():
        metrics = {"overall_accuracy": fit}
        if mcc and method in mcc:
            metrics["mcc"] = mcc[method]
        (folder / names[method]).write_text(json.dumps({"metrics": metrics}))


def _write_report(net: Path, best):
    ref = net / "refinement"
    ref.mkdir(parents=True, exist_ok=True)
    (ref / "refinement_report.json").write_text(json.dumps({"metadata": {"best_iteration": best}}))


# ---------------------------------------------------------------------------
# constants and ModelPaths
# ---------------------------------------------------------------------------
def test_constants():
    assert bm.NETWORK_SNAPSHOT == "network_snapshot.json"
    assert bm.EQUATIONS_SNAPSHOT == "equations_snapshot.json"
    assert bm.TESTS_SNAPSHOT == "reconciled_perturbation_dataset_snapshot.json"
    assert bm.LEGACY_TESTS_SNAPSHOTS == ("reconciled_perturbation_dataset_AFTER.json",)
    assert bm.BASELINE_CHECKSUMS == "baseline_checksums.json"
    assert bm.METHODS == ("Algebraic", "ODE", "RWR")
    assert bm.RESULT_FILES["Algebraic"] == ("script_validation_results.json",
                                            "algebraic_validation_results.json")
    assert bm.ITERATION_RESULT_NAMES["Algebraic"] == "algebraic_validation_results.json"


def test_baseline_paths(tmp_path):
    p = bm.baseline_paths(tmp_path)
    assert p.iteration is None and p.label == "baseline"
    assert p.net_dir == tmp_path.resolve()
    assert p.results_dir == tmp_path.resolve() / "validation"
    assert p.network == tmp_path.resolve() / "network" / "network.json"
    assert p.equations == tmp_path.resolve() / "network" / "algebraic_equations.json"
    assert p.tests == tmp_path.resolve() / "data" / "reconciled_perturbation_dataset.json"


def test_paths_are_absolute_from_a_relative_net_dir(tmp_path, monkeypatch):
    (tmp_path / "net").mkdir()
    monkeypatch.chdir(tmp_path)
    p = bm.iteration_paths("net", 2)
    assert p.net_dir.is_absolute() and p.network.is_absolute()
    assert p.label == "iteration_2"
    assert p.results_dir == (tmp_path / "net" / "refinement" / "iteration_2").resolve()


def test_iteration_paths_prefers_the_new_tests_snapshot(tmp_path):
    it = tmp_path / "refinement" / "iteration_1"
    it.mkdir(parents=True)
    # nothing on disk: the new names
    p = bm.iteration_paths(tmp_path, 1)
    assert (p.network.name, p.equations.name, p.tests.name) == (
        bm.NETWORK_SNAPSHOT, bm.EQUATIONS_SNAPSHOT, bm.TESTS_SNAPSHOT)
    # only the legacy name: the legacy file
    (it / "reconciled_perturbation_dataset_AFTER.json").write_text("{}")
    assert bm.iteration_paths(tmp_path, 1).tests.name == "reconciled_perturbation_dataset_AFTER.json"
    # both: the new name wins
    (it / bm.TESTS_SNAPSHOT).write_text("{}")
    assert bm.iteration_paths(tmp_path, 1).tests.name == bm.TESTS_SNAPSHOT


# ---------------------------------------------------------------------------
# iteration discovery
# ---------------------------------------------------------------------------
def test_iteration_numbers_sorted_numerically(tmp_path):
    ref = tmp_path / "refinement"
    for name in ("iteration_10", "iteration_2", "iteration_0", "iteration_x", "iteration_3_old"):
        (ref / name).mkdir(parents=True)
    (ref / "iteration_7").write_text("a file, not an iteration")
    assert bm.iteration_numbers(tmp_path) == [0, 2, 10]
    assert bm.iteration_numbers(tmp_path / "missing") == []


def test_refinement_ran(tmp_path):
    assert bm.refinement_ran(tmp_path) is False
    it = tmp_path / "refinement" / "iteration_0"
    it.mkdir(parents=True)
    assert bm.refinement_ran(tmp_path) is False          # empty iteration folder
    (it / bm.NETWORK_SNAPSHOT).write_text("{}")
    assert bm.refinement_ran(tmp_path) is True


# ---------------------------------------------------------------------------
# results_in / fit_of / best_method (moved from export_supplementary)
# ---------------------------------------------------------------------------
def test_results_in_reads_both_algebraic_names_and_skips_bad_files(tmp_path):
    _write_results(tmp_path, {"Algebraic": 70.0}, name_for={"Algebraic": "algebraic_validation_results.json"})
    _write_results(tmp_path, {"Algebraic": 80.0}, name_for={"Algebraic": "script_validation_results.json"})
    (tmp_path / "ode_validation_results.json").write_text("{not json")
    (tmp_path / "rwr_validation_results.json").write_text(json.dumps({"error": "failed"}))
    res = bm.results_in(tmp_path)
    assert set(res) == {"Algebraic"}
    assert res["Algebraic"]["metrics"]["overall_accuracy"] == 80.0   # Step 4 name first
    assert bm.results_in(tmp_path / "missing") == {}


@pytest.mark.parametrize("res, expected", [
    ({"metrics": {"overall_accuracy": 81}}, 81.0),
    ({"metrics": {"overall_accuracy": 81.4}}, 81.4),
    ({"metrics": {"overall_accuracy": True}}, None),
    ({"metrics": {"overall_accuracy": "81"}}, None),
    ({"metrics": {}}, None),
    ({}, None),
    (None, None),
])
def test_fit_of(res, expected):
    assert bm.fit_of(res) == expected


def test_best_method_ties_go_to_mcc_then_method_order():
    r = lambda fit, mcc=None: {"metrics": {"overall_accuracy": fit, **({"mcc": mcc} if mcc is not None else {})}}
    assert bm.best_method({"Algebraic": r(80), "ODE": r(90), "RWR": r(85)}) == "ODE"
    assert bm.best_method({"Algebraic": r(90, 0.5), "ODE": r(90, 0.7)}) == "ODE"
    assert bm.best_method({"Algebraic": r(90, 0.7), "ODE": r(90, 0.7), "RWR": r(90, 0.7)}) == "Algebraic"
    assert bm.best_method({"RWR": r(50)}) == "RWR"
    assert bm.best_method({}) == ""


# ---------------------------------------------------------------------------
# best_iteration / best_model
# ---------------------------------------------------------------------------
def test_best_iteration_none_without_refinement(tmp_path):
    assert bm.best_iteration(tmp_path) is None
    p = bm.best_model(tmp_path)
    assert p.iteration is None and p.label == "baseline"


def test_best_iteration_uses_the_report_pointer(tmp_path):
    ref = tmp_path / "refinement"
    _write_results(ref / "iteration_0", {"Algebraic": 70.0})
    _write_results(ref / "iteration_1", {"Algebraic": 90.0})
    _write_results(ref / "iteration_2", {"Algebraic": 80.0})
    _write_report(tmp_path, 2)
    assert bm.best_iteration(tmp_path) == 2          # the pointer wins over a higher fit


def test_best_iteration_falls_back_to_highest_fit(tmp_path):
    ref = tmp_path / "refinement"
    _write_results(ref / "iteration_0", {"Algebraic": 70.0, "ODE": 75.0})
    _write_results(ref / "iteration_1", {"Algebraic": 60.0, "ODE": 88.0})
    _write_results(ref / "iteration_2", {"Algebraic": 85.0})
    (ref / "iteration_3").mkdir()                     # no results: never chosen
    assert bm.best_iteration(tmp_path) == 1           # no report
    _write_report(tmp_path, 3)                        # pointer to an iteration without results
    assert bm.best_iteration(tmp_path) == 1
    _write_report(tmp_path, 9)                        # pointer to a missing iteration
    assert bm.best_iteration(tmp_path) == 1


def test_best_iteration_tie_goes_to_the_later_iteration(tmp_path):
    ref = tmp_path / "refinement"
    _write_results(ref / "iteration_1", {"ODE": 88.0})
    _write_results(ref / "iteration_2", {"RWR": 88.0})
    assert bm.best_iteration(tmp_path) == 2


def test_best_model_new_layout(tmp_path):
    it = tmp_path / "refinement" / "iteration_1"
    _write_results(it, {"Algebraic": 90.0})
    for name in (bm.NETWORK_SNAPSHOT, bm.EQUATIONS_SNAPSHOT, bm.TESTS_SNAPSHOT):
        (it / name).write_text("{}")
    _write_report(tmp_path, 1)
    p = bm.best_model(tmp_path)
    assert (p.iteration, p.label) == (1, "iteration_1")
    assert p.results_dir == it.resolve()
    assert p.network == it.resolve() / bm.NETWORK_SNAPSHOT
    assert p.equations == it.resolve() / bm.EQUATIONS_SNAPSHOT
    assert p.tests == it.resolve() / bm.TESTS_SNAPSHOT


def test_best_model_legacy_refined_network(tmp_path):
    """Networks built by the original pipeline: refinement/refined_network.json holds the
    best model and the iteration folder has results but no snapshot."""
    ref = tmp_path / "refinement"
    _write_results(ref / "iteration_1", {"Algebraic": 70.0})
    _write_results(ref / "iteration_2", {"Algebraic": 90.0})
    (ref / "refined_network.json").write_text("{}")
    (ref / "refined_equations.json").write_text("{}")
    p = bm.best_model(tmp_path)
    assert p.iteration == 2
    assert p.network == ref.resolve() / "refined_network.json"
    assert p.equations == ref.resolve() / "refined_equations.json"
    # a non-best iteration never gets the legacy file
    assert bm.iteration_paths(tmp_path, 1).network == (ref / "iteration_1").resolve() / bm.NETWORK_SNAPSHOT
    # a snapshot, once present, wins over the legacy file
    (ref / "iteration_2" / bm.NETWORK_SNAPSHOT).write_text("{}")
    assert bm.best_model(tmp_path).network == (ref / "iteration_2").resolve() / bm.NETWORK_SNAPSHOT


def test_best_model_reads_data_tests_when_a_legacy_iteration_has_no_tests_snapshot(tmp_path):
    """The original pipeline often left the tests in data/ only; iteration_paths stays strict
    (the validators need to see the file is missing) but the reader falls back."""
    it = tmp_path / "refinement" / "iteration_1"
    _write_results(it, {"Algebraic": 90.0})
    (it / bm.NETWORK_SNAPSHOT).write_text("{}")
    assert bm.iteration_paths(tmp_path, 1).tests == it.resolve() / bm.TESTS_SNAPSHOT
    assert bm.best_model(tmp_path).tests == bm.baseline_paths(tmp_path).tests
    (it / bm.TESTS_SNAPSHOT).write_text("{}")
    assert bm.best_model(tmp_path).tests == it.resolve() / bm.TESTS_SNAPSHOT


# ---------------------------------------------------------------------------
# the two committed fixtures (read through tmp copies)
# ---------------------------------------------------------------------------
def test_sorghum_fixture_resolves_to_iteration_1(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    assert bm.iteration_numbers(net) == [0, 1] and bm.refinement_ran(net)
    p = bm.best_model(net)
    assert p.iteration == 1
    for f in (p.network, p.equations, p.tests):
        assert f.is_file(), f
    assert p.tests.name == bm.TESTS_SNAPSHOT
    assert set(bm.results_in(p.results_dir)) == {"Algebraic", "ODE", "RWR"}


def test_pea_fixture_reads_the_legacy_tests_snapshot(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    p = bm.best_model(net)
    assert p.iteration == 1
    assert p.tests.name == "reconciled_perturbation_dataset_AFTER.json" and p.tests.is_file()
    assert p.network.name == bm.NETWORK_SNAPSHOT and p.network.is_file()


def test_fixture_without_refinement_is_the_baseline(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    shutil.rmtree(net / "refinement")
    p = bm.best_model(net)
    assert p == bm.baseline_paths(net)
    assert set(bm.results_in(p.results_dir)) == {"Algebraic", "ODE", "RWR"}


# ---------------------------------------------------------------------------
# light_io reads every file the resolver can return with the right kind
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name, kind", [
    (bm.NETWORK_SNAPSHOT, "network"),
    (bm.EQUATIONS_SNAPSHOT, "algebraic_equations"),
    (bm.TESTS_SNAPSHOT, "reconciled"),
    *[(legacy, "reconciled") for legacy in bm.LEGACY_TESTS_SNAPSHOTS],
    (bm.LEGACY_REFINED_NETWORK, "network"),
    (bm.LEGACY_REFINED_EQUATIONS, "algebraic_equations"),
    ("network.json", "network"),
    ("algebraic_equations.json", "algebraic_equations"),
    ("ode_equations.json", "ode_equations"),
    ("reconciled_perturbation_dataset.json", "reconciled"),
])
def test_kind_of_knows_snapshot_and_legacy_names(name, kind):
    import light_io
    assert light_io.kind_of(name) == kind
    assert light_io.kind_of(f"/runs/Net/refinement/iteration_3/{name}") == kind


@pytest.mark.parametrize("name", ["Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"])
def test_resolved_files_load_like_the_baseline(net_copy, name):
    """The validators read the resolver's snapshots (and the legacy refined files) with
    the same loaders they use for network/ and data/."""
    import light_io
    import validation_common as vc
    net = net_copy(name)
    ref = net / "refinement"
    p = bm.best_model(net)
    for equations in (p.equations, ref / bm.LEGACY_REFINED_EQUATIONS):
        algebraic = vc.load_equations(str(equations))
        assert algebraic.phenotype_node, equations
        assert len(algebraic.equations) == len(json.loads(equations.read_text())["equations"])
    for network in (p.network, ref / bm.LEGACY_REFINED_NETWORK):
        nodes = light_io.load(str(network))["nodes"]
        assert "PHENOTYPE" in {n["type"] for n in nodes}, network   # long enum values
    assert vc.load_perturbations(str(p.tests))


# ---------------------------------------------------------------------------
# export_supplementary uses the resolver (the helpers moved, not copied)
# ---------------------------------------------------------------------------
def test_export_helpers_moved_to_best_model():
    import export_supplementary as ex
    for gone in ("_results_in", "_fit", "_best_method", "_best_iteration_dir",
                 "_RESULT_FILES", "_iteration_number"):
        assert not hasattr(ex, gone), gone
    assert ex.best_model is bm


def test_fit_columns_reports_the_best_iteration(net_copy):
    import export_supplementary as ex
    net = net_copy("Stay_Green_In_Sorghum")
    reported = bm.results_in(bm.best_model(net).results_dir)
    cols = ex.fit_columns(net)
    assert cols["fit_post_refinement"] == bm.fit_of(reported[bm.reported_method(reported)])
    pre = bm.results_in(net / "refinement" / "iteration_0")
    assert cols["fit_pre_refinement"] == bm.fit_of(pre[bm.reported_method(pre)])
