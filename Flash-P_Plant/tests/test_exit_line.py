"""The scripts whose exit code the orchestrator acts on print it as their last line.

Agents pipe long script output through `tail` and then reach for `$?` or `${PIPESTATUS}`,
which a hands-off run's permission check denies (three times in each Plan 4 run). With the
code in the output, `… 2>&1 | tail -25` keeps it."""

import subprocess
import sys
from pathlib import Path

import pytest

import cli_exit

SHARED = Path(__file__).resolve().parent.parent / "Agent" / "shared"


def _run(script, *args, cwd):
    return subprocess.run([sys.executable, str(SHARED / script), *map(str, args)],
                          cwd=str(cwd), capture_output=True, text=True, timeout=300)


def _last_line(r):
    return r.stdout.strip().splitlines()[-1]


@pytest.mark.parametrize("returned, code", [(0, 0), (1, 1), (2, 2), (None, 0)])
def test_run_prints_the_code_main_returns(returned, code, capsys):
    with pytest.raises(SystemExit) as e:
        cli_exit.run(lambda: returned)
    assert e.value.code == code
    assert capsys.readouterr().out.strip().splitlines()[-1] == f"exit code: {code}"


def test_run_prints_the_code_of_a_sys_exit_inside_main(capsys):
    def main():
        sys.exit(1)
    with pytest.raises(SystemExit) as e:
        cli_exit.run(main)
    assert e.value.code == 1
    assert capsys.readouterr().out.strip().endswith("exit code: 1")


def test_structure_check_prints_its_exit_code(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    r = _run("check_network_structure.py", net, "--dry-run", cwd=net.parent)
    assert _last_line(r) == f"exit code: {r.returncode}"


def test_validate_schema_prints_its_exit_code(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    r = _run("validate_schema.py", "--network", net, cwd=net.parent)
    assert _last_line(r) == f"exit code: {r.returncode}"


def test_verify_evidence_prints_its_exit_code(tmp_path):
    r = _run("verify_evidence.py", tmp_path / "missing", "--offline", cwd=tmp_path)
    assert r.returncode == 2
    assert _last_line(r) == "exit code: 2"
