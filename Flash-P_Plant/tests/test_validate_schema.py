"""Task 3 regression tests: validate_schema.py --all / --network (spec §2.3)."""

import json
import shutil
import subprocess
import sys

import light_io
import validate_schema


def _run(shared_dir, *args):
    return subprocess.run(
        [sys.executable, str(shared_dir / "validate_schema.py"), *args],
        capture_output=True, text=True,
    )


def _networks_under(base, net_copy, *names):
    """Copy fixture networks side by side under ``base`` (a fake networks/ folder)."""
    base.mkdir(parents=True, exist_ok=True)
    return [shutil.copytree(net_copy(n), base / n) for n in names]


def test_find_network_dirs_uses_network_root(net_copy, tmp_path):
    base = tmp_path / "nets"
    bud, stay = _networks_under(base, net_copy, "Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum")
    # A baseline snapshot inside refinement/ is not a separate network.
    snap = bud / "refinement" / "iteration_0_baseline" / "network"
    snap.mkdir(parents=True)
    (snap / "network.json").write_text((bud / "network" / "network.json").read_text())
    assert validate_schema.find_network_dirs(base) == sorted([bud, stay])


def test_all_cli_validates_each_network_by_name(net_copy, tmp_path, shared_dir):
    base = tmp_path / "nets"
    _networks_under(base, net_copy, "Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum")
    proc = _run(shared_dir, "--all", str(base), "--quiet")
    assert "Network: Bud_Outgrowth_In_Pea" in proc.stdout
    assert "Network: Stay_Green_In_Sorghum" in proc.stdout
    assert "Network: network" not in proc.stdout
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_all_cli_catches_an_invalid_network_file(net_copy, tmp_path, shared_dir):
    base = tmp_path / "nets"
    (root,) = _networks_under(base, net_copy, "Bud_Outgrowth_In_Pea")
    p = root / "network" / "network.json"
    d = json.loads(p.read_text())
    d["edges"][0]["x"] = 0  # not a valid sign
    p.write_text(json.dumps(d))
    proc = _run(shared_dir, "--all", str(base), "--quiet")
    assert proc.returncode == 1
    assert "FAIL: network/network.json" in proc.stdout


def test_all_cli_with_no_networks_fails(tmp_path, shared_dir):
    empty = tmp_path / "empty"
    empty.mkdir()
    proc = _run(shared_dir, "--all", str(empty))
    assert proc.returncode == 1
    assert "No networks" in proc.stdout


def test_step1_snapshot_is_skipped(net_copy):
    root = net_copy("Bud_Outgrowth_In_Pea")
    (root / "data" / "_step1_snapshot" / "curated_edges.json").write_text("{not json")
    results = validate_schema.validate_network(root, quiet=True)
    assert not any("_step1_snapshot" in k for k in results), results


def test_refinement_iteration_reconciled_snapshot_is_validated(net_copy):
    root = net_copy("Bud_Outgrowth_In_Pea")
    p = root / "refinement" / "iteration_1" / "reconciled_perturbation_dataset_AFTER.json"
    d = json.loads(p.read_text())
    d["perturbations"][0]["m"] = 0.0  # scalar gene_modifiers: must be a dict
    p.write_text(json.dumps(d))
    results = validate_schema.validate_network(root, quiet=True)
    key = "refinement/iteration_1/reconciled_perturbation_dataset_AFTER.json"
    assert key in results and "gene_modifiers must be a dict" in results[key][0]


def test_refinement_iteration_sensitivity_is_validated(net_copy):
    root = net_copy("Stay_Green_In_Sorghum")
    p = root / "refinement" / "iteration_1" / "rwr_sensitivity.json"
    d = json.loads(p.read_text())
    del d["results"]
    p.write_text(json.dumps(d))
    results = validate_schema.validate_network(root, quiet=True)
    assert "refinement/iteration_1/rwr_sensitivity.json" in results


def test_detect_schema_iteration_mapping(tmp_path):
    it = tmp_path / "Net" / "refinement" / "iteration_2"
    expect = {
        "fixes_applied.json": "IterationFixesFile",
        "reconciled_perturbation_dataset_snapshot.json": "ReconciledPerturbationFile",
        "ode_sensitivity.json": "ODESensitivityFile",
        "rwr_sensitivity.json": "RWRSensitivityFile",
        "network_snapshot.json": "NetworkFile",
        "equations_snapshot.json": "AlgebraicEquationsFile",
        "algebraic_validation_results.json": "ValidationResultsFile",
        "accuracy_metrics.json": "AccuracyMetricsFile",
        "ode_steady_states.json": None,
    }
    for name, model in expect.items():
        got = validate_schema.detect_schema(it / name)
        assert (got.__name__ if got else None) == model, name
    # Outside an iteration_N folder the fragment rules do not apply.
    assert validate_schema.detect_schema(tmp_path / "Net" / "data" / "ode_sensitivity.json") is None


def test_toon_curated_edges_validates_under_network_cli(net_copy, shared_dir):
    """Review focus: a legacy TOON curated_edges.json (as the original pipeline wrote) passes --network."""
    root = net_copy("Bud_Outgrowth_In_Pea")
    p = root / "data" / "curated_edges.json"
    data = light_io.read_raw(str(p))
    # One gap edge makes the union-of-columns path write blank "gap" cells for the rest.
    data["edges"][0]["gap"] = True
    from toon_helpers import write_toon
    write_toon(p, data, "curated_edges")
    assert p.read_text(encoding="utf-8").startswith("#meta ")
    # As a Windows editor would leave it: leading blank line and CRLF endings.
    p.write_bytes(b"\r\n" + p.read_bytes().replace(b"\n", b"\r\n"))
    proc = _run(shared_dir, "--network", str(root), "--quiet")
    assert "curated_edges.json" not in proc.stdout, proc.stdout
    assert proc.returncode == 0, proc.stdout + proc.stderr
    back = light_io.read_raw(str(p))
    assert back["edges"][0]["gap"] is True
    assert back["edges"][1]["gap"] == ""
    assert len(back["edges"]) == len(data["edges"])
