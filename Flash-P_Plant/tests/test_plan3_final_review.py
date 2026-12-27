"""Plan 3 final whole-branch review fixes (2026-09-29): ways the reported fit could still be
inflated or misreported.

  1  a hand-written ``duplicate_of:`` flag dropped any test from scoring; the validators now
     honour it only toward an earlier test with the same encoding key, and check 8 blocks on
     every flag the encoding checklist would not set;
  2  export and the Studio now define a relabel (and a removal) exactly as check 8 does, through
     ``best_model.relabels_and_removals``; export adds ``tests_removed``;
  3  edits to iteration_0 itself are reported (advisory) and cannot hide a relabel (the
     data/ label is a reference once baseline_checksums.json exists);
  5-8 Table S8 parameters, duplicate_tests_skipped, tests_excluded and the Studio card describe
     the reported model;
  9-10 check 8 names a missing tests snapshot, and reports tests added during refinement.

See .superpowers/sdd/2026-09-29-trim3-plan3-honesty-and-trait-agnostic/final-findings.md.
"""
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import best_model
import check_network_structure as cns
import encoding_checklist
import export_supplementary as ex
import light_io
import network_to_studio as studio
import refined_fixture as rf
import validation_common as vc
from test_structure_check import CLEAN_EDGES, CLEAN_EV, CLEAN_NODES, _add_iteration, _write_net

SORGHUM = "Stay_Green_In_Sorghum"


def _load(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _save(path: Path, data) -> None:
    Path(path).write_text(json.dumps(data), encoding="utf-8")


def _run(script: str, *args, cwd: Path, ok=(0,)):
    p = subprocess.run([sys.executable, str(rf.SHARED / script), *map(str, args)], cwd=str(cwd),
                       capture_output=True, text=True, timeout=900)
    assert p.returncode in ok, f"{script} exit {p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}"
    return p


def _c8(net: Path, paths=None):
    paths = paths or best_model.best_model(net)
    return cns.audit_network(paths.network, net, paths)["check_8_relabels"]


@pytest.fixture(scope="module")
def refined(tmp_path_factory) -> Path:
    return rf.build_refined_pea(tmp_path_factory.mktemp("refined_final"))


@pytest.fixture
def refined_copy(refined, tmp_path) -> Path:
    dst = tmp_path / refined.name
    shutil.copytree(refined, dst)
    return dst


# --------------------------------------------------------------------------- 1: duplicate flags
def _row(tid, ed="up", m=None, fl=None):
    r = {"id": tid, "g": "A", "pt": "ko", "ed": ed, "ng": ["A"], "m": m or {"A": 0.0},
         "exo": {}, "cb": "WT", "rt": "em", "d": "10.1111/t"}
    if fl:
        r["fl"] = list(fl)
    return r


def _tests_file(path: Path, rows) -> Path:
    _save(path, {"metadata": {"phenotype_node": "Ph"}, "perturbations": list(rows)})
    return path


def test_encoding_key_is_one_implementation_shared_with_the_checklist():
    short = _row("T1", m={"A": 0.0})
    long_form = {"test_id": "T1", "gene_modifiers": {"A": 0.0}, "exogenous_supply": {},
                 "comparison_baseline": "wild_type", "expected_direction": "increased"}
    assert vc.encoding_key(short) == vc.encoding_key(long_form)
    assert not hasattr(encoding_checklist, "_encoding_key")      # no second copy
    assert encoding_checklist.duplicates_of([short, _row("T2")]) == {"T2": "T1"}


def test_duplicate_flag_honoured_only_toward_an_earlier_identical_encoding(tmp_path):
    rows = [
        _row("T001"), _row("T002", fl=["duplicate_of:T001"]),                 # genuine
        _row("T003", ed="dn", fl=["duplicate_of:T001"]),                       # other direction
        _row("T004", m={"A": 2.0}, fl=["duplicate_of:T001"]),                  # other encoding
        _row("T005", fl=["duplicate_of:T099"]),                                # original absent
        _row("T006", fl=["duplicate_of:T007"]), _row("T007"),                  # points forward
    ]
    perts = vc.load_perturbations(str(_tests_file(tmp_path / "reconciled_perturbation_dataset.json", rows)))
    keep, dups = vc.split_duplicates(perts)
    assert dups == ["T002"]
    assert [p.test_id for p in keep] == ["T001", "T003", "T004", "T005", "T006", "T007"]


def test_mutual_duplicate_flags_never_drop_both_tests(tmp_path):
    rows = [_row("T001", fl=["duplicate_of:T002"]), _row("T002", fl=["duplicate_of:T001"]),
            _row("T003", ed="dn", fl=["duplicate_of:T004"]),
            _row("T004", ed="nc", fl=["duplicate_of:T003"])]
    perts = vc.load_perturbations(str(_tests_file(tmp_path / "reconciled_perturbation_dataset.json", rows)))
    keep, dups = vc.split_duplicates(perts)
    assert dups == ["T002"]                      # same encoding: scored once, the lower id kept
    assert [p.test_id for p in keep] == ["T001", "T003", "T004"]    # different: both scored

    net = _write_net(tmp_path / "net", CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net, 1, tests={"metadata": {"phenotype_node": "Ph"}, "perturbations": rows},
                   fixes=[])
    c8 = _c8(net)
    assert not c8["passed"]
    assert c8["unverified_duplicate_flags"] == [{"id": "T001", "claims": "T002"},
                                                {"id": "T003", "claims": "T004"},
                                                {"id": "T004", "claims": "T003"}]


def test_fake_duplicate_flags_do_not_change_fit_and_check8_names_them(net_copy, monkeypatch, capsys):
    """The reviewer's experiment: flag the 18 algebraic failures of sorghum iteration_1's
    committed results (scored at the old 0.05 threshold) ``duplicate_of:T001``. Before the fix
    the flagged tests were dropped: the algebraic fit went to 100.0% and check 8 said nothing.
    Now the fit is the unflagged re-run's (both re-runs score at today's 0.01 threshold)."""
    net = net_copy(SORGHUM)
    it = best_model.iteration_paths(net, 1)
    committed = _load(it.results_dir / "algebraic_validation_results.json")
    failing = sorted(r["test_id"] for r in committed["detailed_results"] if not r["correct"])
    assert len(failing) == 18
    _run("flashp_validator.py", net, "--iteration", 1, cwd=net.parent)
    clean = _load(it.results_dir / "algebraic_validation_results.json")["metrics"]
    assert clean["overall_accuracy"] < 100.0

    raw = _load(it.tests)
    for t in raw["perturbations"]:
        if t["id"] in failing:
            t["fl"] = ["duplicate_of:T001"]
    _save(it.tests, raw)
    _run("flashp_validator.py", net, "--iteration", 1, cwd=net.parent)
    after = _load(it.results_dir / "algebraic_validation_results.json")["metrics"]
    assert after["overall_accuracy"] == clean["overall_accuracy"]
    assert after["duplicate_tests"] == []

    c8 = _c8(net)
    assert not c8["passed"]
    assert c8["unverified_duplicate_flags"] == [{"id": t, "claims": "T001"} for t in failing]
    monkeypatch.setattr(sys, "argv", ["check_network_structure.py", str(net)])
    code = cns.main()
    out = capsys.readouterr().out
    assert code == 1
    assert "18 duplicate_of flag(s) the encoding checklist would not set" in out
    assert f"{failing[0]} claims duplicate_of:T001" in out


def test_checklist_flags_are_verified_and_check8_passes(refined):
    c8 = _c8(refined)
    assert c8["unverified_duplicate_flags"] == [] and c8["passed"]


def test_unverified_duplicate_flag_blocks_on_a_baseline_audit(tmp_path):
    """Check 8's relabel part is skipped without refinement, but the validators still score
    the baseline tests, so a hand-written duplicate flag there blocks too."""
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _tests_file(net / "data" / "reconciled_perturbation_dataset.json",
                [_row("T1"), _row("T2", ed="dn", fl=["duplicate_of:T1"])])
    c8 = cns.audit_network(net / "network" / "network.json")["check_8_relabels"]
    assert c8["skipped"] == "refinement did not run"
    assert not c8["passed"] and c8["unverified_duplicate_flags"] == [{"id": "T2", "claims": "T1"}]


# --------------------------------------------------------------------------- 2: one relabel definition
def test_relabels_and_removals_on_the_refined_fixture(refined):
    ch = best_model.relabels_and_removals(refined, best_model.best_model(refined))
    assert ch.relabels == {rf.RELABEL_ID: rf.RELABEL_FROM}
    assert ch.removed == [rf.EXCLUDE_ID]
    assert ch.added == [rf.DUPLICATE_ID]
    assert ch.without_ed0 == [] and not ch.tests_snapshot_missing


def test_sorghum_relabels_without_ed0_are_counted_by_export_and_shown_by_the_studio(net_copy):
    """Sorghum's refinement relabelled T101-T103 dn -> up without keeping ed0; check 8 already
    found them against iteration_0, export (ed0 only) counted 0."""
    net = net_copy(SORGHUM)
    fit = ex.fit_columns(net)
    assert fit["tests_relabelled"] == 3
    assert fit["tests_removed"] == 0 and fit["tests_excluded"] == 0
    # The reported method (ODE) of iteration_1 fits 93 of 97, T101-T103 predicted up.
    # Against the original labels (dn) those three are wrong: 90 / 97 = 92.8%.
    ode = _load(net / "refinement" / "iteration_1" / "ode_validation_results.json")
    rows = {r["test_id"]: r for r in ode["detailed_results"]}
    assert len(rows) == 97 and all(rows[t]["predicted_direction"] == "increased"
                                   for t in ("T101", "T102", "T103"))
    assert fit["fit_original_labels"] == 92.8

    tests = studio.build_network_entry(net, {}, {}, with_fulltext=False)["tests"]
    assert tests["T101"]["ed0"] == "decreased" and tests["T101"]["ed"] == "increased"


def test_fit_columns_report_tests_removed_next_to_tests_excluded(refined):
    i = ex.FIT_COLUMNS.index("tests_removed")
    assert ex.FIT_COLUMNS[i + 1] == "tests_excluded"
    fit = ex.fit_columns(refined)
    assert fit["tests_removed"] == 1 and fit["tests_excluded"] == 1


def test_silent_removal_is_counted_in_tests_removed(refined_copy):
    fixes = refined_copy / "refinement" / "iteration_1" / "fixes_applied.json"
    d = _load(fixes)
    d["fixes"] = [f for f in d["fixes"] if f["action"] != "test_exclusion"]
    _save(fixes, d)
    rp = refined_copy / "refinement" / "refinement_report.json"
    rep = _load(rp)
    rep["fixes_applied"] = [f for f in rep["fixes_applied"] if f["action"] != "test_exclusion"]
    _save(rp, rep)
    fit = ex.fit_columns(refined_copy)
    assert fit["tests_removed"] == 1 and fit["tests_excluded"] == 0


def test_network_summary_and_table_s8_carry_tests_removed(refined_copy):
    _run("export_supplementary.py", refined_copy, cwd=refined_copy.parent)
    sup = refined_copy / "supplementary"
    with open(sup / "Fig_Data" / "network_summary.csv", newline="", encoding="utf-8") as f:
        summary = next(csv.DictReader(f))
    with open(sup / "Table_S8_method_comparison.csv", newline="", encoding="utf-8") as f:
        s8 = list(csv.DictReader(f))
    assert summary["tests_removed"] == "1"
    assert {r["tests_removed"] for r in s8} == {"1"}


# --------------------------------------------------------------------------- 3: iteration_0 edits
def test_edited_iteration0_is_reported_and_the_relabel_still_found(refined_copy):
    """Launder the T023 relabel: write the new label into iteration_0, drop ed0 and the fix.
    The data/ label (a byte copy of iteration_0 at init) still shows the change."""
    it0 = best_model.iteration_paths(refined_copy, 0).tests
    raw0 = _load(it0)
    next(t for t in raw0["perturbations"] if t["id"] == rf.RELABEL_ID)["ed"] = rf.RELABEL_TO
    _save(it0, raw0)
    it1 = best_model.iteration_paths(refined_copy, 1)
    raw1 = _load(it1.tests)
    next(t for t in raw1["perturbations"] if t["id"] == rf.RELABEL_ID).pop("ed0")
    _save(it1.tests, raw1)
    fixes = it1.results_dir / "fixes_applied.json"
    d = _load(fixes)
    d["fixes"] = [f for f in d["fixes"] if f["action"] != "test_relabel"]
    _save(fixes, d)

    report = cns.audit_network(it1.network, refined_copy, it1)
    assert report["advisory"]["modified_after_refinement"] == [
        f"refinement/iteration_0/{best_model.TESTS_SNAPSHOT}"]
    c8 = report["check_8_relabels"]
    assert not c8["passed"]
    assert c8["unquoted_relabels"] == [{"id": rf.RELABEL_ID, "ed0": rf.RELABEL_FROM,
                                        "ed": rf.RELABEL_TO}]
    assert ex.fit_columns(refined_copy)["tests_relabelled"] == 1


def test_untouched_iteration0_snapshots_are_not_reported(refined):
    assert cns.modified_after_refinement(refined) == []


# --------------------------------------------------------------------------- 5-8
def test_table_s8_parameters_come_from_the_reported_iterations_results(refined_copy, tmp_path):
    it1 = refined_copy / "refinement" / "iteration_1"
    ode = _load(it1 / "ode_validation_results.json")
    ode["parameters"].update(K=2.0, n=3)
    _save(it1 / "ode_validation_results.json", ode)
    rwr = _load(it1 / "rwr_validation_results.json")
    rwr["best_alpha"] = 0.8
    _save(it1 / "rwr_validation_results.json", rwr)
    out = tmp_path / "s8.csv"
    ex.export_method_comparison(refined_copy, out)
    with open(out, newline="", encoding="utf-8") as f:
        rows = {r["method"]: r for r in csv.DictReader(f)}
    assert rows["ODE"]["parameters"] == "K=2.0, n=3"
    assert rows["RWR"]["parameters"] == "alpha=0.8"


def test_duplicate_tests_skipped_counts_what_the_validator_skipped(refined_copy):
    it1 = best_model.iteration_paths(refined_copy, 1)
    raw = _load(it1.tests)
    raw["perturbations"][0].setdefault("fl", []).append("duplicate_of:T999")   # never honoured
    _save(it1.tests, raw)
    best = best_model.results_in(it1.results_dir)["Algebraic"]     # the best method here
    skipped = best["metrics"]["duplicate_tests"]
    # The pea tests hold 21 identical encodings of their own, plus T900.
    assert len(skipped) == 22 and rf.DUPLICATE_ID in skipped
    assert ex.fit_columns(refined_copy)["duplicate_tests_skipped"] == 22   # not the 23 flags


def test_tests_excluded_ignores_iterations_after_the_best(net_copy):
    net = net_copy(SORGHUM)
    rp = net / "refinement" / "refinement_report.json"
    rep = _load(rp)
    rep["fixes_applied"].append({"iteration": 2, "action": "test_exclusion", "test_id": "T050",
                                 "description": "T050 excluded", "reason": "later iteration"})
    _save(rp, rep)
    assert ex.fit_columns(net)["tests_excluded"] == 0     # best iteration is 1


def test_studio_card_of_an_unrefined_run_comes_from_the_result_files(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    shutil.rmtree(net / "refinement")
    acc = net / "validation" / "accuracy_metrics.json"
    d = _load(acc)
    d["algebraic"]["accuracy"] = 12.3                     # stale copy: must not be shown
    _save(acc, d)
    entry = studio.build_network_entry(net, {}, {}, with_fulltext=False)
    assert entry["model"] == "baseline"
    want = best_model.fit_of(best_model.results_in(net / "validation")["Algebraic"])
    assert entry["accuracy"]["algebraic"]["accuracy"] == want == 98.5


def test_studio_card_falls_back_to_accuracy_metrics_without_result_files(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    shutil.rmtree(net / "refinement")
    for name in ("script_validation_results.json", "ode_validation_results.json",
                 "rwr_validation_results.json"):
        (net / "validation" / name).unlink()
    acc = _load(net / "validation" / "accuracy_metrics.json")
    entry = studio.build_network_entry(net, {}, {}, with_fulltext=False)
    assert entry["accuracy"] == acc


# --------------------------------------------------------------------------- 9-10
def test_missing_tests_snapshot_is_named_not_listed_as_removals(tmp_path):
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    rows = {"metadata": {"phenotype_node": "Ph"}, "perturbations": [_row("T1"), _row("T2")]}
    _add_iteration(net, 0, tests=rows, best=False)
    _add_iteration(net, 1, fixes=[])                     # no tests snapshot
    c8 = cns.check_relabels(net, best_model.iteration_paths(net, 1))
    assert not c8["passed"]
    assert c8["removed_without_exclusion"] == []
    assert c8["message"] == "iteration_1 has no tests snapshot"


def test_tests_added_during_refinement_are_reported_without_blocking(refined, monkeypatch, capsys):
    c8 = _c8(refined)
    assert c8["passed"]
    assert c8["added_during_refinement"] == [{"id": rf.DUPLICATE_ID, "in_raw_dataset": False}]
    monkeypatch.setattr(sys, "argv", ["check_network_structure.py", str(refined)])
    code = cns.main()
    out = capsys.readouterr().out
    assert code == 0
    assert f"added during refinement: {rf.DUPLICATE_ID} (not in data/perturbation_dataset.json)" in out


def test_tests_excluded_counts_each_excluded_test_once(refined_copy):
    """Grain_Yield (sorghum_yield_1): iteration 1 excluded T013 and was reverted; iteration 2
    started from iteration 0 and excluded T013 again. One test is out of the reported model,
    so tests_excluded is 1, not the 2 fixes; an exclusion whose test is back in the reported
    model (a reverted iteration's) is not counted at all."""
    rp = refined_copy / "refinement" / "refinement_report.json"
    rep = _load(rp)
    excl = [f for f in rep["fixes_applied"] if f["action"] == "test_exclusion"]
    assert len(excl) == 1
    kept = best_model.read_test_rows(best_model.best_model(refined_copy).tests)
    still_in = str(kept[0].get("id") or kept[0].get("test_id"))
    rep["fixes_applied"] += [dict(excl[0]),                                 # repeated exclusion
                             {**excl[0], "test_id": still_in}]              # reverted exclusion
    _save(rp, rep)
    fit = ex.fit_columns(refined_copy)
    assert fit["tests_removed"] == 1 and fit["tests_excluded"] == 1
