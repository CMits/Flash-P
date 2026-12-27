"""step1_snapshot.py: the literature judge's first step, as one allowlisted script call.

In both Plan 4 hands-off runs the judge's own `cd …; mkdir …; cp …` was denied by the
run-only permission list, so the snapshot was missing (sorghum_2) or written another way
(tomato_1)."""

import shutil
import subprocess
import sys
from pathlib import Path

import step1_snapshot as ss

SCRIPT = Path(__file__).resolve().parent.parent / "Agent" / "shared" / "step1_snapshot.py"
FILES = ("curated_edges.json", "perturbation_dataset.json")


def _run(*args, cwd):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                          cwd=str(cwd), capture_output=True, text=True, timeout=120)


def _fresh(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    shutil.rmtree(net / "data" / "_step1_snapshot", ignore_errors=True)
    return net


def test_copies_both_step1_files_byte_for_byte(net_copy):
    net = _fresh(net_copy)
    folder = ss.snapshot(net)
    assert folder == (net / "data" / "_step1_snapshot").resolve()
    for name in FILES:
        assert (folder / name).read_bytes() == (net / "data" / name).read_bytes()


def test_rerun_with_identical_files_is_a_no_op(net_copy):
    net = _fresh(net_copy)
    ss.snapshot(net)
    r = _run(net, cwd=net.parent)
    assert r.returncode == 0, r.stderr
    assert "already" in r.stdout


def test_refuses_to_overwrite_a_snapshot_that_differs(net_copy):
    # the judge has already appended: a new snapshot would hide what it added
    net = _fresh(net_copy)
    ss.snapshot(net)
    before = (net / "data" / "_step1_snapshot" / FILES[0]).read_bytes()
    with open(net / "data" / FILES[0], "ab") as f:
        f.write(b"\n")
    r = _run(net, cwd=net.parent)
    assert r.returncode == 1
    assert "differs" in r.stderr
    assert (net / "data" / "_step1_snapshot" / FILES[0]).read_bytes() == before


def test_missing_step1_file_exits_1_and_writes_nothing(net_copy):
    net = _fresh(net_copy)
    (net / "data" / FILES[1]).unlink()
    r = _run(net, cwd=net.parent)
    assert r.returncode == 1
    assert FILES[1] in r.stderr
    assert not (net / "data" / "_step1_snapshot").exists()


def test_missing_network_folder_exits_2(tmp_path):
    r = _run(tmp_path / "nope", cwd=tmp_path)
    assert r.returncode == 2
