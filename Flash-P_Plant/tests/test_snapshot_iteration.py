"""Plan 3 Task 2: snapshot_iteration.py makes each refinement iteration self-contained
(addendum §1.1, P2). It only ever writes inside <NET>/refinement/."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

import best_model as bm
import light_io
import snapshot_iteration as si

SCRIPT = Path(__file__).resolve().parent.parent / "Agent" / "shared" / "snapshot_iteration.py"


def _tree_hashes(root, skip="refinement"):
    """sha256 of every file under root, except the refinement/ folder."""
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and p.relative_to(root).parts[0] != skip}


def _run(*args, cwd):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                          cwd=str(cwd), capture_output=True, text=True, timeout=120)


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------
def test_init_copies_the_baseline_into_iteration_0(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")          # has a legacy iteration_1, no iteration_0
    before = _tree_hashes(net)
    it0 = si.init_iteration0(net)
    assert it0 == (net / "refinement" / "iteration_0").resolve()
    pairs = {
        bm.NETWORK_SNAPSHOT: net / "network" / "network.json",
        bm.EQUATIONS_SNAPSHOT: net / "network" / "algebraic_equations.json",
        bm.TESTS_SNAPSHOT: net / "data" / "reconciled_perturbation_dataset.json",
        "algebraic_validation_results.json": net / "validation" / "script_validation_results.json",
        "ode_validation_results.json": net / "validation" / "ode_validation_results.json",
        "rwr_validation_results.json": net / "validation" / "rwr_validation_results.json",
    }
    for name, src in pairs.items():
        assert (it0 / name).read_bytes() == src.read_bytes(), name
    sums = json.loads((it0 / bm.BASELINE_CHECKSUMS).read_text())
    assert sums == {rel: light_io.sha256_file(str(net / rel)) for rel in (
        "network/network.json", "network/algebraic_equations.json",
        "data/reconciled_perturbation_dataset.json")}
    assert sorted(p.name for p in it0.iterdir()) == sorted([*pairs, bm.BASELINE_CHECKSUMS])
    assert _tree_hashes(net) == before                 # nothing outside refinement/ changed
    # iteration_0 is a valid resolver iteration
    assert set(bm.results_in(bm.iteration_paths(net, 0).results_dir)) == {"Algebraic", "ODE", "RWR"}


def test_init_refuses_when_iteration_0_exists(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")          # already has iteration_0
    before = sorted(p.name for p in (net / "refinement" / "iteration_0").iterdir())
    with pytest.raises(si.SnapshotError, match="already exists"):
        si.init_iteration0(net)
    assert sorted(p.name for p in (net / "refinement" / "iteration_0").iterdir()) == before


def test_init_without_validation_results_copies_the_model_only(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    for f in (net / "validation").glob("*_validation_results.json"):
        f.unlink()
    it0 = si.init_iteration0(net)
    assert (it0 / bm.NETWORK_SNAPSHOT).is_file() and (it0 / bm.TESTS_SNAPSHOT).is_file()
    assert not list(it0.glob("*_validation_results.json"))


def test_init_with_a_missing_model_file_writes_nothing(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    (net / "network" / "algebraic_equations.json").unlink()
    with pytest.raises(si.SnapshotError, match="algebraic_equations.json"):
        si.init_iteration0(net)
    assert not (net / "refinement" / "iteration_0").exists()


# ---------------------------------------------------------------------------
# next
# ---------------------------------------------------------------------------
def test_next_copies_the_highest_iteration_model_without_results(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    si.init_iteration0(net)
    it1 = net / "refinement" / "iteration_1"          # legacy: tests under the _AFTER name
    it2 = si.next_iteration(net)
    assert it2 == (net / "refinement" / "iteration_2").resolve()
    assert sorted(p.name for p in it2.iterdir()) == sorted(
        [bm.NETWORK_SNAPSHOT, bm.EQUATIONS_SNAPSHOT, bm.TESTS_SNAPSHOT])
    assert (it2 / bm.NETWORK_SNAPSHOT).read_bytes() == (it1 / bm.NETWORK_SNAPSHOT).read_bytes()
    assert (it2 / bm.EQUATIONS_SNAPSHOT).read_bytes() == (it1 / bm.EQUATIONS_SNAPSHOT).read_bytes()
    assert (it2 / bm.TESTS_SNAPSHOT).read_bytes() == (
        it1 / "reconciled_perturbation_dataset_AFTER.json").read_bytes()
    # a new iteration without results is never the best model
    assert bm.best_iteration(net) == 1


def test_next_from_a_chosen_iteration(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    it0 = si.init_iteration0(net)
    it2 = si.next_iteration(net, from_n=0)
    assert it2.name == "iteration_2"                   # numbered after the highest, not after K
    for name in (bm.NETWORK_SNAPSHOT, bm.EQUATIONS_SNAPSHOT, bm.TESTS_SNAPSHOT):
        assert (it2 / name).read_bytes() == (it0 / name).read_bytes(), name


def test_next_needs_iteration_0(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")          # legacy iteration_1 only
    with pytest.raises(si.SnapshotError, match="iteration_0"):
        si.next_iteration(net)
    assert bm.iteration_numbers(net) == [1]


def test_next_from_a_missing_iteration(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    with pytest.raises(si.SnapshotError, match="iteration_7"):
        si.next_iteration(net, from_n=7)
    assert bm.iteration_numbers(net) == [0, 1]


# ---------------------------------------------------------------------------
# command line (run from the project root with a relative <NET>, as the agents do)
# ---------------------------------------------------------------------------
def test_cli_init_next_and_exit_codes(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    rel = net.name
    r = _run(rel, "init", cwd=net.parent)
    assert r.returncode == 0, r.stderr
    assert "iteration_0" in r.stdout
    r = _run(rel, "init", cwd=net.parent)
    assert r.returncode == 1 and "already exists" in (r.stdout + r.stderr)
    r = _run(rel, "next", cwd=net.parent)
    assert r.returncode == 0, r.stderr
    assert "iteration_2" in r.stdout
    r = _run(rel, "next", "--from", "0", cwd=net.parent)
    assert r.returncode == 0 and "iteration_3" in r.stdout
    r = _run(rel, "next", "--from", "9", cwd=net.parent)
    assert r.returncode == 1
    r = _run(rel, "init", "--from", "0", cwd=net.parent)
    assert r.returncode == 2
    r = _run("no_such_network", "init", cwd=net.parent)
    assert r.returncode == 2 and "no_such_network" in (r.stdout + r.stderr)
    assert "Traceback" not in r.stderr
