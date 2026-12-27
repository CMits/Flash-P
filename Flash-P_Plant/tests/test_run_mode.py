"""Run modes (spec 2026-10-08-run-modes-design): the mode a network was built in is recorded
in pipeline_manifest.json at Step 0 and copied into network_summary.csv."""
import csv
import json
import subprocess
import sys

import export_supplementary as ex
import record_provenance


def test_run_mode_alone_creates_a_manifest(tmp_path):
    net = tmp_path / "Grain_Size"
    (net / "data").mkdir(parents=True)
    record_provenance.record_mode(net, "trim")
    m = json.loads((net / "pipeline_manifest.json").read_text())
    assert m["run_mode"] == "trim" and m["steps"] == [] and m["current_step"] == 0


def test_a_later_step_keeps_the_run_mode(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    record_provenance.record_mode(net, "max")
    record_provenance.record_step(net, 6, "claude-haiku-4-5")
    m = json.loads((net / "pipeline_manifest.json").read_text())
    assert m["run_mode"] == "max" and any(s["step"] == 6 for s in m["steps"])


def test_cli_takes_run_mode_without_step(tmp_path, shared_dir):
    net = tmp_path / "N"
    net.mkdir()
    r = subprocess.run([sys.executable, str(shared_dir / "record_provenance.py"), str(net),
                        "--run-mode", "trim"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads((net / "pipeline_manifest.json").read_text())["run_mode"] == "trim"
    bad = subprocess.run([sys.executable, str(shared_dir / "record_provenance.py"), str(net),
                          "--run-mode", "fast"], capture_output=True, text=True)
    assert bad.returncode == 2
    neither = subprocess.run([sys.executable, str(shared_dir / "record_provenance.py"), str(net)],
                             capture_output=True, text=True)
    assert neither.returncode == 2


def test_old_manifests_have_no_mode(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    assert ex.run_mode_of(net) == ""
    assert ex.run_mode_of(net / "does_not_exist") == ""


def test_network_summary_carries_the_mode(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    record_provenance.record_mode(net, "trim")
    r = subprocess.run([sys.executable, str(shared_dir / "export_supplementary.py"), str(net)],
                       capture_output=True, text=True, cwd=str(net))
    assert r.returncode == 0, r.stderr
    with open(net / "supplementary" / "Fig_Data" / "network_summary.csv", newline="") as f:
        row = next(csv.DictReader(f))
    assert row["run_mode"] == "trim"


def test_network_summary_mode_is_blank_when_not_recorded(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    r = subprocess.run([sys.executable, str(shared_dir / "export_supplementary.py"), str(net)],
                       capture_output=True, text=True, cwd=str(net))
    assert r.returncode == 0, r.stderr
    with open(net / "supplementary" / "Fig_Data" / "network_summary.csv", newline="") as f:
        row = next(csv.DictReader(f))
    assert row["run_mode"] == ""


def test_a_manifest_started_at_step_0_gets_phenotype_and_species_later(net_copy):
    """Review: the Step 0 manifest has only the folder name; Step 6 fills in network.json's metadata."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    (net / "pipeline_manifest.json").unlink()
    nj = net / "network" / "network.json"
    held = nj.read_bytes()
    nj.unlink()
    record_provenance.record_mode(net, "trim")
    nj.write_bytes(held)
    record_provenance.record_step(net, 6, "claude-haiku-5-5")
    m = json.loads((net / "pipeline_manifest.json").read_text())
    assert m["metadata"]["species"] == "Pisum sativum"
    assert m["metadata"]["phenotype"] == "Bud Outgrowth in Pea"
    assert m["run_mode"] == "trim"


def test_cli_takes_the_cheap_mode(tmp_path, shared_dir):
    net = tmp_path / "N"
    net.mkdir()
    r = subprocess.run([sys.executable, str(shared_dir / "record_provenance.py"), str(net),
                        "--run-mode", "cheap"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads((net / "pipeline_manifest.json").read_text())["run_mode"] == "cheap"
