"""Plan 4 Task 2: --sensitivity without --csv/--full-state writes validation results
that validate_schema.py accepts (addendum §2 item 5; Plan 3 ruling 14)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("script,results,best_key", [
    ("ode_validator.py", "ode_validation_results.json", "best_parameters"),
    ("rwr_validator.py", "rwr_validation_results.json", "best_alpha"),
])
def test_sensitivity_without_csv_writes_schema_valid_results(net_copy, script, results, best_key):
    net = net_copy("Bud_Outgrowth_In_Pea")
    run = subprocess.run([sys.executable, f"Agent/shared/{script}", str(net), "--sensitivity"],
                         cwd=ROOT, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    out = net / "validation" / results
    report = json.loads(out.read_text(encoding="utf-8"))
    for key in ("flash_p_version", "phenotype", "species", "metrics", "detailed_results"):
        assert key in report, key
    check = subprocess.run([sys.executable, "Agent/shared/validate_schema.py", str(out)],
                           cwd=ROOT, capture_output=True, text=True)
    assert "PASS" in check.stdout and "FAIL" not in check.stdout, check.stdout[-2000:]

    sens_name = results.replace("validation_results", "sensitivity_results")
    sens = json.loads((net / "validation" / sens_name).read_text(encoding="utf-8"))
    if best_key == "best_parameters":            # the written report is the sweep's best
        assert report["parameters"]["K"] == sens["best_parameters"]["K"]
        assert report["parameters"]["n"] == sens["best_parameters"]["n"]
    else:
        assert report["best_alpha"] == sens["best_alpha"]
