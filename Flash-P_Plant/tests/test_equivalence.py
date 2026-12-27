"""The trim3 validators must reproduce the original engine exactly (ratios), differing only in
the direction threshold. The original is extracted from ~/Flash-P at commit b369673 (read-only)."""
import json
import math
import shutil
import subprocess
import sys
import tarfile
import io
from pathlib import Path

import pytest

ORIG_REPO = Path.home() / "Flash-P"
ORIG_COMMIT = "b369673"
SHARED = Path(__file__).resolve().parent.parent / "Agent" / "shared"


@pytest.fixture(scope="module")
def original_shared(tmp_path_factory) -> Path:
    if not (ORIG_REPO / ".git").exists():
        pytest.skip("original repo ~/Flash-P not available")
    out = tmp_path_factory.mktemp("orig")
    blob = subprocess.run(
        ["git", "-C", str(ORIG_REPO), "archive", "--format=tar", ORIG_COMMIT, "Flash-P_Plant/Claude/Agent/shared"],
        check=True, capture_output=True).stdout
    tarfile.open(fileobj=io.BytesIO(blob)).extractall(out)
    return out / "Flash-P_Plant" / "Claude" / "Agent" / "shared"


# The ODE validator's reported propagation is log-linear (trim3-ode-variants); these tests pin the
# Hill engine, which it still runs with --propagation hill.
HILL = {"ode_validator.py": ("--propagation", "hill")}


def _run(shared: Path, script: str, net: Path, *extra: str) -> None:
    """Like test_chain.py's helper: surface stdout/stderr in the assertion message
    instead of letting a bare CalledProcessError hide what the validator printed."""
    p = subprocess.run([sys.executable, str(shared / script), str(net), *extra],
                       capture_output=True, text=True, cwd=str(net.parent), timeout=900)
    assert p.returncode == 0, (f"{shared / script} exit {p.returncode}\n"
                               f"STDOUT:\n{p.stdout[-2000:]}\nSTDERR:\n{p.stderr[-2000:]}")


def _ratios(net: Path, fname: str) -> dict:
    d = json.loads((net / "validation" / fname).read_text())
    return {r["test_id"]: r for r in d["detailed_results"]}


def _metrics(net: Path, fname: str) -> dict:
    return json.loads((net / "validation" / fname).read_text())["metrics"]


@pytest.mark.parametrize("name", ["Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"])
@pytest.mark.parametrize("script,fname", [
    ("flashp_validator.py", "script_validation_results.json"),
    ("ode_validator.py", "ode_validation_results.json"),
])
def test_ratios_identical_and_threshold_only_difference(original_shared, net_copy, tmp_path, name, script, fname):
    from validation_common import classify_direction, DIRECTION_THRESHOLD, REFERENCE_THRESHOLD

    net_new = net_copy(name)
    net_old = tmp_path / "old" / name
    shutil.copytree(net_new, net_old)

    _run(original_shared, script, net_old)
    # the Hill ODE stays the original engine; the reported model on this branch is log-linear
    _run(SHARED, script, net_new, *HILL.get(script, ()))

    # M6: trim3's fit re-scored at the reference threshold (0.05) is the same
    # quantity as the original's overall_accuracy (the original always scored at
    # 0.05, before D8 moved the live threshold to 0.01) — same tests, same ratios,
    # same classification rule at that one threshold.
    old_metrics, new_metrics = _metrics(net_old, fname), _metrics(net_new, fname)
    assert new_metrics["fit_at_reference_threshold"] == old_metrics["overall_accuracy"]

    old, new = _ratios(net_old, fname), _ratios(net_new, fname)
    assert set(old) == set(new), "same tests must be scored"
    for tid, o in old.items():
        n = new[tid]
        ro, rn = o["ratio"], n["ratio"]
        if ro is None or (isinstance(ro, float) and math.isinf(ro)):
            assert rn is None, f"{tid}: infinite ratio must now serialise as null"
            continue
        assert math.isclose(ro, rn, rel_tol=1e-9, abs_tol=1e-12), f"{tid}: ratio changed {ro} -> {rn}"
        # At the reference threshold, trim3's classification reproduces the original prediction
        assert classify_direction(rn, REFERENCE_THRESHOLD) == o["predicted_direction"], tid
        # At the new threshold, only borderline tests may change
        if abs(rn - 1) >= REFERENCE_THRESHOLD or abs(rn - 1) < DIRECTION_THRESHOLD:
            assert n["predicted_direction"] == o["predicted_direction"], tid


# Plan 3 equivalence (addendum §3): the baseline fit of both committed fixtures, measured with
# the validators at master 657e7f2 (before Plan 3). Plan 3 changes only which files the
# validators read and write (--iteration) and skips tests flagged duplicate_of:; the committed
# fixtures carry no flags, so every number must be unchanged.
PRE_PLAN3_FIT = {
    ("Bud_Outgrowth_In_Pea", "flashp_validator.py"): dict(
        overall_accuracy=98.5, correct=65, total=66, mcc=0.97, cohens_kappa=0.9695,
        fit_at_reference_threshold=98.5, direction_only_fit=100.0),
    ("Bud_Outgrowth_In_Pea", "ode_validator.py"): dict(
        overall_accuracy=95.5, correct=63, total=66, mcc=0.9085, cohens_kappa=0.9068,
        fit_at_reference_threshold=95.5, direction_only_fit=98.4),
    ("Bud_Outgrowth_In_Pea", "rwr_validator.py"): dict(
        overall_accuracy=93.9, correct=62, total=66, mcc=0.8782, cohens_kappa=0.8746,
        fit_at_reference_threshold=None, direction_only_fit=98.4),
    ("Stay_Green_In_Sorghum", "flashp_validator.py"): dict(
        overall_accuracy=97.9, correct=95, total=97, mcc=0.9557, cohens_kappa=0.9547,
        fit_at_reference_threshold=81.4, direction_only_fit=97.9),
    ("Stay_Green_In_Sorghum", "ode_validator.py"): dict(
        overall_accuracy=81.4, correct=79, total=97, mcc=0.641, cohens_kappa=0.6201,
        fit_at_reference_threshold=81.4, direction_only_fit=81.4),
    ("Stay_Green_In_Sorghum", "rwr_validator.py"): dict(
        overall_accuracy=100.0, correct=97, total=97, mcc=1.0, cohens_kappa=1.0,
        fit_at_reference_threshold=None, direction_only_fit=100.0),
}
_RESULT_NAME = {"flashp_validator.py": "script_validation_results.json",
                "ode_validator.py": "ode_validation_results.json",
                "rwr_validator.py": "rwr_validation_results.json"}


@pytest.mark.parametrize("name,script", sorted(PRE_PLAN3_FIT))
def test_baseline_fit_unchanged_by_plan3(net_copy, name, script):
    import light_io
    net = net_copy(name)
    tests = light_io.read_raw(str(net / "data" / "reconciled_perturbation_dataset.json"))["perturbations"]
    # The equivalence holds because no committed test carries a duplicate_of: flag. (Both
    # fixtures do contain identical encodings; running encoding_checklist.py on the baseline
    # would flag them and change these numbers — that is a deliberate Plan 3 change, not drift.)
    assert not any(str(f).startswith("duplicate_of:") for t in tests for f in t.get("fl", []))

    _run(SHARED, script, net, *HILL.get(script, ()))
    m = json.loads((net / "validation" / _RESULT_NAME[script]).read_text())["metrics"]
    assert {k: m[k] for k in PRE_PLAN3_FIT[(name, script)]} == PRE_PLAN3_FIT[(name, script)]
    assert m["duplicate_tests"] == [] and m["skipped_tests"] == []
