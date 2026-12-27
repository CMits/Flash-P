"""Plan 3 Task 4 — encoding_checklist.py: mechanical flags in fl, recomputed on every run,
agent flags kept, no test added/removed/renumbered and no field but fl changed."""
import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

import encoding_checklist as ec

PEA = "Bud_Outgrowth_In_Pea"
RECON = Path("data") / "reconciled_perturbation_dataset.json"


def _t(tid, **kw):
    base = {"id": tid, "g": "A", "pt": "ko", "ed": "up", "ng": ["A"], "m": {"A": 0.0},
            "exo": {}, "cb": "WT", "rt": "em", "d": "10.1000/p1"}
    base.update(kw)
    return base


def _fl(tests):
    return {t["id"]: t.get("fl", []) for t in tests}


# ------------------------------------------------------------------ apply_checklist

def test_duplicate_of_names_the_lowest_id_and_leaves_it_unflagged():
    tests = [_t("T003", d="10.1000/p3"), _t("T001"),
             _t("T002", ed="increased", cb="wild_type", bm={}, d="10.1000/p2"),
             _t("T004", m={"A": 0.5}), _t("T005", ed="dn", d="10.1000/p5"),
             _t("T006", exo={"SL": 1.0}, cb="mutant"), _t("T007", cb="epistasis", bm={"B": 0.0})]
    found = ec.apply_checklist(tests, None, None)
    fl = _fl(tests)
    assert fl["T001"] == ["n_papers:3"]              # the kept test; p1, p2, p3
    assert fl["T002"] == ["duplicate_of:T001"]      # ed / cb spelling and empty bm normalised
    assert fl["T003"] == ["duplicate_of:T001"]      # DOI is not part of the encoding
    for tid in ("T004", "T005", "T006", "T007"):    # m, ed, exo+cb, cb+bm differ
        assert not any(f.startswith("duplicate_of:") for f in fl[tid]), tid
    assert found["duplicate_of"] == ["T003", "T002"]  # test-list order
    assert found["n_papers"] == ["T001"]


def test_n_papers_counts_distinct_dois_of_a_duplicate_group():
    two = [_t("T001", d="10.1000/A"), _t("T002", d="doi:10.1000/a"), _t("T003", d="10.1000/b")]
    one = [_t("T001"), _t("T002"), _t("T003", d="")]
    ec.apply_checklist(two, None, None)
    ec.apply_checklist(one, None, None)
    assert _fl(two) == {"T001": ["n_papers:2"], "T002": ["duplicate_of:T001"],
                        "T003": ["duplicate_of:T001"]}
    assert _fl(one) == {"T001": [], "T002": ["duplicate_of:T001"], "T003": ["duplicate_of:T001"]}
    assert "fl" not in one[0]
    once = copy.deepcopy(two)
    ec.apply_checklist(two, None, None)
    assert two == once


def test_twin_flags_both_tests_of_an_opposite_pair_from_one_paper():
    tests = [_t("T010"), _t("T011", pt="oe", m={"A": 2.0}, ed="dn"),
             _t("T012", pt="oe", m={"A": 3.0}, ed="dn"),
             _t("T020", d="10.1000/other", pt="oe", m={"A": 2.0}, ed="dn"),    # other paper
             _t("T030", d="10.1000/q"), _t("T031", d="10.1000/q", pt="oe", m={"A": 2.0}),  # same ed
             _t("T040", d=""), _t("T041", d="", pt="oe", m={"A": 2.0}, ed="dn"),          # no DOI
             _t("T050", d="10.1000/r", ng=["A", "B"], m={"A": 0.0, "B": 2.0}),              # mixed class
             _t("T051", d="10.1000/r", ng=["B", "A"], m={"A": 2.0, "B": 2.0}, ed="dn")]
    found = ec.apply_checklist(tests, None, None)
    fl = {tid: [f for f in flags if f.startswith("twin:")] for tid, flags in _fl(tests).items()}
    assert fl["T010"] == ["twin:T011"]              # first partner by id
    assert fl["T011"] == ["twin:T010"]
    assert fl["T012"] == ["twin:T010"]
    for tid in ("T020", "T030", "T031", "T040", "T041", "T050", "T051"):
        assert fl[tid] == [], tid
    assert found["twin"] == ["T010", "T011", "T012"]


def test_baseline_suspect_is_a_treated_mutant_scored_against_wild_type():
    tests = [_t("T001", exo={"SL": 1.0}), _t("T002", exo={"SL": 1.0}, cb="mutant"),
             _t("T003", exo={"SL": 1.0}, m={"A": 1.0}), _t("T004"),
             _t("T005", exo={"SL": 1.0}, m={"A": 0.0}, cb="Wild-Type")]
    found = ec.apply_checklist(tests, None, None)
    assert found["baseline_suspect"] == ["T001", "T005"]


def test_inv_comes_from_the_test_or_from_step1():
    tests = [_t("T001", inv=True), _t("T002", d="10.1000/b"), _t("T003", d="10.1000/c")]
    raw = {"perturbations": [{"id": "T002", "g": "A", "pt": "ko", "ed": "up", "inv": True},
                             {"id": "T003", "g": "A", "pt": "ko", "ed": "up"}]}
    found = ec.apply_checklist(tests, None, raw)
    assert found["inv"] == ["T001", "T002"]
    assert tests[0]["inv"] is True                   # the field itself is not touched


def test_opposite_class_is_copied_from_evidence_json():
    tests = [_t("T001"), _t("T002", d="10.1000/b"), _t("T003", d="10.1000/c")]
    evidence = {"perturbations": [{"id": "T001", "flags": ["opposite_class_cue"]},
                                  {"id": "T002", "opposite_class_cue": True},
                                  {"id": "T003", "flags": []}]}
    found = ec.apply_checklist(tests, evidence, None)
    assert found["opposite_class"] == ["T001", "T002"]
    assert "opposite_class" in tests[0]["fl"]


def test_script_flags_are_recomputed_and_agent_flags_kept_in_order():
    tests = [_t("T001", fl=["polarity_suspect", "duplicate_of:T999", "twin:T888", "n_papers:4",
                            "opposite_class", "opposite_class_cue", "baseline_suspect",
                            "inv", "paralog_suspect", "inverse_note"])]
    ec.apply_checklist(tests, None, None)
    assert tests[0]["fl"] == ["polarity_suspect", "paralog_suspect", "inverse_note"]


def test_idempotent_and_only_fl_changes():
    tests = [_t("T001", fl=["polarity_suspect"]), _t("T002", d="10.1000/b"),
             _t("T003", pt="oe", m={"A": 2.0}, ed="dn"), _t("T004", exo={"SL": 1.0}, inv=True)]
    evidence = {"perturbations": [{"id": "T004", "flags": ["opposite_class_cue"]}]}
    before = copy.deepcopy(tests)
    first = ec.apply_checklist(tests, evidence, None)
    once = copy.deepcopy(tests)
    second = ec.apply_checklist(tests, evidence, None)
    assert tests == once and first == second
    assert [t["id"] for t in tests] == [t["id"] for t in before]
    for b, a in zip(before, tests):
        assert {k: v for k, v in a.items() if k != "fl"} == {k: v for k, v in b.items() if k != "fl"}
    assert tests[1]["fl"] == ["duplicate_of:T001"]    # same encoding as T001, other paper


def test_a_test_without_flags_gets_no_fl_key():
    tests = [_t("T001")]
    ec.apply_checklist(tests, None, None)
    assert "fl" not in tests[0]


# ------------------------------------------------------------------ CLI

def _run(shared_dir, *args, cwd):
    return subprocess.run([sys.executable, str(shared_dir / "encoding_checklist.py"), *args],
                          cwd=str(cwd), capture_output=True, text=True, timeout=120)


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_cli_flags_the_pea_tests_in_place(shared_dir, net_copy):
    net = net_copy(PEA)
    original = json.loads((net / RECON).read_text())
    ev_path = net / "data" / "evidence.json"
    evidence = json.loads(ev_path.read_text())
    next(r for r in evidence["perturbations"] if r["id"] == "T014")["flags"] = ["opposite_class_cue"]
    ev_path.write_text(json.dumps(evidence))

    proc = _run(shared_dir, str(net), cwd=net.parent)
    assert proc.returncode == 0, proc.stderr
    after = json.loads((net / RECON).read_text())
    assert [t["id"] for t in after["perturbations"]] == [t["id"] for t in original["perturbations"]]
    for b, a in zip(original["perturbations"], after["perturbations"]):
        assert {k: v for k, v in a.items() if k != "fl"} == b
    assert after["metadata"] == original["metadata"]
    fl = {t["id"]: t.get("fl", []) for t in after["perturbations"]}
    # T001, T002 and T059 are the same RMS1 knockout (up, WT) cited from three papers
    assert "duplicate_of:T001" in fl["T002"] and "duplicate_of:T001" in fl["T059"]
    assert not any(f.startswith("duplicate_of:") for f in fl["T001"])
    assert "n_papers:2" in fl["T001"]               # T002 and T059 cite the same paper
    assert "opposite_class" in fl["T014"]
    for kind in ec.FLAG_TYPES:
        assert f"  {kind}: " in proc.stdout, kind


def test_cli_second_run_leaves_the_file_byte_identical(shared_dir, net_copy):
    net = net_copy(PEA)
    assert _run(shared_dir, str(net), cwd=net.parent).returncode == 0
    once = (net / RECON).read_bytes()
    assert _run(shared_dir, str(net), cwd=net.parent).returncode == 0
    assert (net / RECON).read_bytes() == once


def test_cli_iteration_writes_only_that_iterations_tests(shared_dir, net_copy):
    net = net_copy(PEA)
    target = net / "refinement" / "iteration_1" / "reconciled_perturbation_dataset_AFTER.json"
    before = _tree(net)
    proc = _run(shared_dir, str(net), "--iteration", "1", cwd=net.parent)
    assert proc.returncode == 0, proc.stderr
    after = _tree(net)
    changed = {k for k in before if before[k] != after.get(k)} | (set(after) - set(before))
    assert changed == {target.relative_to(net).as_posix()}
    assert "iteration_1" in proc.stdout


def test_cli_inv_from_step1_dataset(shared_dir, net_copy):
    import light_io
    net = net_copy(PEA)
    raw_path = net / "data" / "perturbation_dataset.json"        # TOON in the pea fixture
    raw = light_io.read_raw(str(raw_path))
    next(t for t in raw["perturbations"] if t["id"] == "T003")["inv"] = True
    light_io.dump_slim(str(raw_path), raw, "perturbation_dataset")
    assert _run(shared_dir, str(net), cwd=net.parent).returncode == 0
    t3 = next(t for t in json.loads((net / RECON).read_text())["perturbations"] if t["id"] == "T003")
    assert "inv" in t3["fl"]


@pytest.mark.parametrize("args", [["{net}", "--iteration", "7"], ["{net}/missing_run"]])
def test_cli_missing_tests_file_exits_1(shared_dir, net_copy, args):
    net = net_copy(PEA)
    proc = _run(shared_dir, *[a.format(net=net) for a in args], cwd=net.parent)
    assert proc.returncode == 1
    assert "not found" in proc.stderr


def test_cli_unreadable_tests_file_exits_1(shared_dir, net_copy):
    net = net_copy(PEA)
    (net / RECON).write_text("{not json")
    proc = _run(shared_dir, str(net), cwd=net.parent)
    assert proc.returncode == 1
    assert (net / RECON).read_text() == "{not json"


def test_reviewed_analogue_and_members_cover_each_actual_component():
    test = _t("T001", g="A1 + A2 + Analogue", pt="rescue",
              ng=["Family","Ligand"], m={"Family":0}, exo={"Ligand":1}, cb="mutant")
    members = {"Family":["A1","A2"]}
    assert ec.condition_unencoded(test, {"Family","Ligand"}, members)
    assert not ec.condition_unencoded(test, {"Family","Ligand"}, members, {"Analogue":"Ligand"})
    test["exo"] = {}
    assert ec.condition_unencoded(test, {"Family","Ligand"}, members, {"Analogue":"Ligand"})
