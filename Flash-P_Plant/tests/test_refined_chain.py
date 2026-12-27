"""Full offline chain on a refined network (Plan 3 Task 10; contract §3.8).

The fixture is built once per module by ``refined_fixture.build_refined_pea`` in a tmp copy of
the pea fixture; tests that break it on purpose work on their own copy.
"""
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import refined_fixture as rf

SHARED = rf.SHARED


def run(args, cwd, ok_codes=(0,)):
    p = subprocess.run([sys.executable, *map(str, args)], cwd=str(cwd), capture_output=True,
                       text=True, timeout=1200)
    assert p.returncode in ok_codes, (f"{args[0]} exit {p.returncode}\nSTDOUT:\n{p.stdout[-3000:]}"
                                      f"\nSTDERR:\n{p.stderr[-2000:]}")
    return p


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_tests(path: Path) -> dict:
    return {t["id"]: t for t in json.loads(path.read_text(encoding="utf-8"))["perturbations"]}


@pytest.fixture(scope="module")
def refined(tmp_path_factory) -> Path:
    return rf.build_refined_pea(tmp_path_factory.mktemp("refined"))


@pytest.fixture
def refined_copy(refined, tmp_path) -> Path:
    dst = tmp_path / refined.name
    shutil.copytree(refined, dst)
    return dst


# --------------------------------------------------------------------------- fixture shape

def test_fixture_has_the_new_iteration_layout(refined):
    import best_model
    it = best_model.iteration_paths(refined, rf.ITERATION)
    for f in (it.network, it.equations, it.tests, it.results_dir / "fixes_applied.json",
              *(it.results_dir / n for n in best_model.ITERATION_RESULT_NAMES.values())):
        assert f.exists(), f
    assert it.tests.name == best_model.TESTS_SNAPSHOT
    assert not (it.results_dir / "script_validation_results.json").exists()
    assert (refined / "refinement" / "iteration_0" / best_model.BASELINE_CHECKSUMS).exists()
    assert best_model.best_model(refined).label == f"iteration_{rf.ITERATION}"

    tests = load_tests(it.tests)
    assert tests[rf.RELABEL_ID]["ed"] == rf.RELABEL_TO and tests[rf.RELABEL_ID]["ed0"] == rf.RELABEL_FROM
    assert rf.EXCLUDE_ID not in tests
    assert f"duplicate_of:{rf.DUPLICATE_SOURCE_ID}" in tests[rf.DUPLICATE_ID]["fl"]
    nodes = {n["id"]: n for n in json.loads(it.network.read_text())["nodes"]}
    assert nodes[rf.COMPOSITE_ID]["mb"] == rf.COMPOSITE_MEMBERS

    # network/, validation/ and data/ tests are exactly the committed fixture's: the refinement
    # lives only in refinement/ (evidence.json is the one deliberate pre-refinement edit).
    committed = rf.FIXTURES / rf.FIXTURE
    for rel in ("network/network.json", "network/algebraic_equations.json", "network/ode_equations.json",
                "data/reconciled_perturbation_dataset.json", "validation/script_validation_results.json",
                "validation/ode_validation_results.json", "validation/rwr_validation_results.json"):
        assert sha(refined / rel) == sha(committed / rel), rel
    # ... and the committed fixture still has its own, original-pipeline refinement folder.
    assert (committed / "refinement" / "refined_network.json").exists()


# --------------------------------------------------------------------------- structure check

def test_structure_check_passes_on_the_best_iteration(refined):
    p = run([SHARED / "check_network_structure.py", refined, "--dry-run"], refined.parent)
    assert "Audited: iteration_1" in p.stdout

    import best_model
    import check_network_structure as cns
    paths = best_model.best_model(refined)
    report = cns.audit_network(paths.network, net_dir=refined, paths=paths)
    assert report["audited"] == "iteration_1"
    assert all(report[k]["passed"] for k in cns.CHECK_KEYS), {
        k: report[k] for k in cns.CHECK_KEYS if not report[k]["passed"]}

    c6 = report["check_6_evidence"]
    assert c6["unchecked"] == [] and c6["blocking"] == []
    assert not c6.get("members_not_curated")
    got = {(m["source"].upper(), m["target"].upper(), m["via_source"].upper(), m["via_target"].upper())
           for m in c6["composite_matches"]}
    assert got == {("AUXIN", "TIR1_ARF", "AUXIN", "PSTIR1"),
                   ("TIR1_ARF", "RMS1", "PSARF", "RMS1"),
                   ("TIR1_ARF", "PSIPT1", "PSARF", "PSIPT1")}

    c8 = cns.check_relabels(refined, paths)
    assert c8["passed"] and c8["relabels"] == 1 and c8["gated"] == 1 and c8["excluded"] == 1
    assert c8["unquoted_relabels"] == [] and c8["exclusions_without_reason"] == []
    assert c8["quote_checks"] == "not run (pass --check-quotes)"
    assert report["advisory"]["modified_after_refinement"] == []


@pytest.mark.parametrize("broken", ["relabel_without_quote", "exclusion_without_reason"])
def test_structure_check_blocks_an_ungated_fix(refined_copy, broken):
    import best_model
    import check_network_structure as cns
    fixes_path = refined_copy / "refinement" / "iteration_1" / "fixes_applied.json"
    fixes = json.loads(fixes_path.read_text())
    for f in fixes["fixes"]:
        if broken == "relabel_without_quote" and f["action"] == "test_relabel":
            f["quote"] = ""
        if broken == "exclusion_without_reason" and f["action"] == "test_exclusion":
            f["reason"] = "  "
    fixes_path.write_text(json.dumps(fixes, indent=2))

    run([SHARED / "check_network_structure.py", refined_copy, "--dry-run"], refined_copy.parent,
        ok_codes=(1,))
    paths = best_model.best_model(refined_copy)
    report = cns.audit_network(paths.network, net_dir=refined_copy, paths=paths)
    assert [k for k in cns.CHECK_KEYS if not report[k]["passed"]] == ["check_8_relabels"]
    c8 = cns.check_relabels(refined_copy, paths)
    assert not c8["passed"]
    if broken == "relabel_without_quote":
        assert [u["id"] for u in c8["unquoted_relabels"]] == [rf.RELABEL_ID]
        assert c8["exclusions_without_reason"] == []
    else:
        assert c8["exclusions_without_reason"] == [{"iteration": 1, "test_id": rf.EXCLUDE_ID}]
        assert c8["unquoted_relabels"] == []
    # The baseline is not refined, so check 8 is skipped there. The fixture's baseline predates
    # check 9 (three redundant direct phenotype edges), which is the only check it fails.
    p = run([SHARED / "check_network_structure.py", refined_copy, "--dry-run", "--baseline"],
            refined_copy.parent, ok_codes=(1,))
    assert "Audited: baseline" in p.stdout
    base = best_model.baseline_paths(refined_copy)
    report = cns.audit_network(base.network, net_dir=refined_copy, paths=base)
    assert [k for k in cns.CHECK_KEYS if not report[k]["passed"]] == ["check_9_direct_edges"]


# --------------------------------------------------------------------------- schema, checklist, validators

def test_schema_is_valid_including_the_iteration_files(refined):
    run([SHARED / "validate_schema.py", "--network", refined, "--quiet"], refined.parent)


def test_encoding_checklist_on_the_iteration_is_idempotent(refined):
    import best_model
    tests_path = best_model.iteration_paths(refined, rf.ITERATION).tests
    before = tests_path.read_bytes()
    p = run([SHARED / "encoding_checklist.py", refined, "--iteration", rf.ITERATION], refined.parent)
    assert tests_path.read_bytes() == before, "the fixture was built with the checklist already run"
    assert rf.DUPLICATE_ID in p.stdout
    # Never adds, removes or renumbers a test.
    assert set(load_tests(tests_path)) == set(load_tests(best_model.baseline_paths(refined).tests)) \
        - {rf.EXCLUDE_ID} | {rf.DUPLICATE_ID}


@pytest.mark.parametrize("method", ["Algebraic", "ODE", "RWR"])
def test_iteration_results_skip_duplicates_and_exclusions(refined, method):
    import best_model
    it = best_model.iteration_paths(refined, rf.ITERATION)
    res = json.loads((it.results_dir / best_model.ITERATION_RESULT_NAMES[method]).read_text())
    m = res["metrics"]
    flagged = {tid for tid, t in load_tests(it.tests).items()
               if any(f.startswith("duplicate_of:") for f in t.get("fl", []))}
    assert rf.DUPLICATE_ID in flagged
    assert set(m["duplicate_tests"]) == flagged
    assert not set(m["skipped_tests"]) & flagged, "duplicates are listed apart from skipped tests"
    scored = {r["test_id"]: r for r in res["detailed_results"]}
    assert not set(scored) & flagged
    assert rf.EXCLUDE_ID not in scored
    assert scored[rf.RELABEL_ID]["expected_direction"] == "decreased"
    assert m["total"] == len(load_tests(it.tests)) - len(flagged) - len(m["skipped_tests"])


# --------------------------------------------------------------------------- export and viewers

def test_export_reports_fit_of_the_best_iteration(refined):
    import best_model
    import export_supplementary as ex
    run([SHARED / "export_supplementary.py", refined], refined.parent)

    fit = ex.fit_columns(refined)
    assert fit["tests_relabelled"] == 1
    assert fit["tests_excluded"] == 1

    # Recompute fit_original_labels from the best method's results in iteration_1: the
    # relabelled test is predicted "decreased", right under its new label and wrong under ed0.
    results = best_model.results_in(best_model.iteration_paths(refined, rf.ITERATION).results_dir)
    res = results[best_model.reported_method(results)]
    detailed = {r["test_id"]: r for r in res["detailed_results"]}
    assert detailed[rf.RELABEL_ID]["predicted_direction"] == "decreased"
    # the reported fit is scored on the tests whose phenotype changed (metrics.changed_fit)
    changed = [r for r in detailed.values() if r["expected_direction"] != "unchanged"]
    n, correct = len(changed), sum(1 for r in changed if r["correct"])
    assert rf.RELABEL_ID in {r["test_id"] for r in changed}
    assert fit["fit_post_refinement"] == best_model.fit_of(res) == round(100.0 * correct / n, 1)
    # under its original label (nc) the relabelled test leaves the changed-phenotype tests
    assert fit["fit_original_labels"] == round(100.0 * (correct - 1) / (n - 1), 1)
    assert fit["fit_pre_refinement"] == best_model.fit_of(
        best_model.results_in(refined / "validation")[best_model.reported_method(
            best_model.results_in(refined / "validation"))])

    summary = next(csv.DictReader(open(refined / "supplementary" / "Fig_Data" / "network_summary.csv")))
    assert summary["tests_relabelled"] == "1" and summary["tests_excluded"] == "1"
    assert float(summary["fit_original_labels"]) == fit["fit_original_labels"]
    # Option i″: duplicates are counted apart, and replication across papers stays visible.
    # T900 copies T053's DOI too, so T053 gets no n_papers flag (k counts distinct papers).
    best_tests = load_tests(best_model.best_model(refined).tests)
    n_dup = sum(any(f.startswith("duplicate_of:") for f in t.get("fl", [])) for t in best_tests.values())
    n_rep = sum(any(f.startswith("n_papers:") for f in t.get("fl", [])) for t in best_tests.values())
    assert fit["duplicate_tests_skipped"] == n_dup and n_dup >= 1
    assert fit["replicated_tests"] == n_rep and n_rep >= 1
    assert summary["duplicate_tests_skipped"] == str(n_dup) and summary["replicated_tests"] == str(n_rep)
    assert not any(f.startswith("n_papers:") for f in best_tests[rf.DUPLICATE_SOURCE_ID].get("fl", []))

    s3 = {r["test_id"]: r for r in
          csv.DictReader(open(refined / "supplementary" / "Table_S3_reconciled_perturbations.csv"))}
    assert rf.DUPLICATE_ID in s3 and rf.EXCLUDE_ID not in s3
    assert s3[rf.RELABEL_ID]["expected_direction"] == "decreased"
    assert s3[rf.RELABEL_ID]["original_expected_direction"] == "unchanged"
    s4 = (refined / "supplementary" / "Table_S4_algebraic_equations.csv").read_text()
    assert rf.COMPOSITE_ID in s4


def test_cytoscape_visual_and_studio_show_the_best_iteration(refined):
    p = run([SHARED / "network_to_cytoscape.py", refined], refined.parent)
    assert "Model: iteration_1" in p.stdout
    assert rf.COMPOSITE_ID in (refined / "network" / "cytoscape" / "network.graphml").read_text()

    p = run([SHARED / "network_to_visual.py", refined, "--no-static"], refined.parent)
    assert "Model: iteration_1" in p.stdout
    assert rf.COMPOSITE_ID in (refined / "network" / "visual" / "network.html").read_text()

    p = run([SHARED / "network_to_studio.py", refined.parent, "--no-open"], refined.parent)
    assert "1 network(s) embedded" in p.stdout, "iteration snapshots are not separate networks"
    html = (refined.parent / "Flash-P_Studio.html").read_text(encoding="utf-8")
    assert '"model": "iteration_1"' in html
    assert rf.COMPOSITE_ID in html and rf.DUPLICATE_ID in html
