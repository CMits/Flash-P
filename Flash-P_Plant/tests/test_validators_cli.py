"""Task 5 — validator CLIs: shared threshold, cwd-relative paths, exit status,
no error payloads over results, --all <dir>, skipped/unknown reporting, Studio TOL."""
import json
import os
import shutil
import subprocess
import sys

import pytest

NEW_KEYS = ("fit_at_reference_threshold", "direction_only_fit",
            "skipped_tests", "unknown_modifier_nodes")


def _run(shared_dir, args, cwd):
    return subprocess.run(
        [sys.executable, str(shared_dir / "flashp_validator.py"), *args],
        cwd=str(cwd), capture_output=True, text=True, timeout=300)


def _results(net):
    return net / "validation" / "script_validation_results.json"


# ---------------------------------------------------------------- thresholds

def test_validators_use_shared_threshold():
    from validation_common import DIRECTION_THRESHOLD
    from flashp_validator import SimulationConfig
    from ode_validator import ODEConfig
    assert SimulationConfig().direction_threshold == DIRECTION_THRESHOLD == 0.01
    assert ODEConfig().direction_threshold == DIRECTION_THRESHOLD


def test_rwr_threshold_unchanged():
    from rwr_validator import RWRConfig
    assert RWRConfig().threshold == 0.00001


# ---------------------------------------------------------------- CLI

def test_relative_path_from_other_cwd_writes_results(shared_dir, net_copy, tmp_path_factory):
    net = net_copy("Bud_Outgrowth_In_Pea")
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    rel = os.path.relpath(net, elsewhere)
    assert not os.path.isabs(rel)
    _results(net).unlink()

    proc = _run(shared_dir, [rel], cwd=elsewhere)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    text = _results(net).read_text()
    assert "Infinity" not in text
    report = json.loads(text)
    for key in NEW_KEYS:
        assert key in report["metrics"], key
    assert report["parameters"]["direction_threshold"] == 0.01
    assert all(r["direction_threshold"] == 0.01 for r in report["detailed_results"])
    assert report["detailed_results"][0]["evidence_doi"]   # flat doi now read


def test_nonexistent_dir_exits_nonzero(shared_dir, tmp_path):
    proc = _run(shared_dir, ["no_such_network_dir"], cwd=tmp_path)
    assert proc.returncode != 0
    assert "not found" in proc.stderr.lower()


def test_no_args_exits_nonzero(shared_dir, tmp_path):
    assert _run(shared_dir, [], cwd=tmp_path).returncode != 0


def test_missing_inputs_keep_existing_results(shared_dir, net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    before = _results(net).read_bytes()
    for name in ("reconciled_perturbation_dataset.json", "perturbation_dataset.json"):
        (net / "data" / name).unlink()
    proc = _run(shared_dir, [str(net)], cwd=net)
    assert proc.returncode == 1
    assert _results(net).read_bytes() == before


def _edit_reconciled(net, edit):
    path = net / "data" / "reconciled_perturbation_dataset.json"
    data = json.loads(path.read_text())
    edit(data["perturbations"])
    path.write_text(json.dumps(data, indent=2))


def test_nothing_ran_exits_nonzero_and_keeps_results(shared_dir, net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    before = _results(net).read_bytes()

    def all_unknown(perts):
        for p in perts:
            p["ng"] = ["NOT_A_NODE"]
            p["m"] = {"NOT_A_NODE": 0.0}
            p["exo"] = {}
    _edit_reconciled(net, all_unknown)

    proc = _run(shared_dir, [str(net)], cwd=net)
    assert proc.returncode == 1
    assert "No perturbation tests could be executed" in proc.stderr
    assert _results(net).read_bytes() == before


def test_skipped_and_unknown_modifier_nodes_reported(shared_dir, net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")

    def add_tests(perts):
        template = next(p for p in perts if p["id"] == "T001")   # RMS1 knockout
        partial = dict(template, id="T901", ng=["RMS1", "NOT_A_NODE"],
                       m={"RMS1": 0.0, "NOT_A_NODE": 0.0})
        absent = dict(template, id="T902", ng=["ALSO_ABSENT"],
                      m={"ALSO_ABSENT": 0.0})
        perts.extend([partial, absent])
    _edit_reconciled(net, add_tests)

    proc = _run(shared_dir, [str(net)], cwd=net)
    assert proc.returncode == 0, proc.stderr[-2000:]
    report = json.loads(_results(net).read_text())
    assert report["metrics"]["skipped_tests"] == ["T902"]
    assert report["metrics"]["unknown_modifier_nodes"] == {"T901": ["NOT_A_NODE"]}
    assert report["summary"]["skipped"] == 1
    assert "T901: NOT_A_NODE" in proc.stdout


def test_all_scans_given_networks_dir(shared_dir, net_copy, tmp_path_factory):
    net = net_copy("Bud_Outgrowth_In_Pea")
    _results(net).unlink()
    elsewhere = tmp_path_factory.mktemp("cwd_for_all")
    proc = _run(shared_dir, ["--all", os.path.relpath(net.parent, elsewhere)], cwd=elsewhere)
    assert proc.returncode == 0, proc.stderr[-2000:]
    report = json.loads(_results(net).read_text())
    assert set(NEW_KEYS) <= set(report["metrics"])


def test_all_on_empty_dir_exits_nonzero(shared_dir, tmp_path):
    (tmp_path / "empty").mkdir()
    proc = _run(shared_dir, ["--all", "empty"], cwd=tmp_path)
    assert proc.returncode == 1


# ---------------------------------------------------------------- Studio

STUDIO_PROBE = r"""
const vm = require('vm'), fs = require('fs'), path = require('path');
const dir = process.argv[1];
const ctx = {};
vm.createContext(ctx);
for (const f of ['flashp-sim.js', 'flashp-prop-core.js'])
  vm.runInContext(fs.readFileSync(path.join(dir, f), 'utf8'), ctx, {filename: f});
console.log(JSON.stringify({
  tol: ctx.FLASHPPROP.TOL,
  simThreshold: ctx.FLASHPSIM.DIRECTION_THRESHOLD,
  up: ctx.FLASHPSIM.classifyDirection(1.02),
  flat: ctx.FLASHPSIM.classifyDirection(1.005),
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_studio_uses_shared_threshold(shared_dir):
    from validation_common import DIRECTION_THRESHOLD
    proc = subprocess.run(["node", "-e", STUDIO_PROBE, str(shared_dir / "visual")],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for method in ("algebraic", "psoup", "ode"):
        assert out["tol"][method] == DIRECTION_THRESHOLD
    assert out["tol"]["rwr"] == 1e-3          # RWR unchanged
    assert out["simThreshold"] == DIRECTION_THRESHOLD
    assert out["up"] == "increased" and out["flat"] == "unchanged"
