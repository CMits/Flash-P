"""start_cheap.sh (2026-10-22): an interactive session in which every FLASH-P agent runs on Haiku.

A fake `claude` on PATH records its arguments, environment and working directory."""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "start_cheap.sh"
ALIASES = ("ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
           "ANTHROPIC_DEFAULT_HAIKU_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")

FAKE_CLAUDE = r"""#!/usr/bin/env bash
if [[ "$1" == auth && "$2" == status ]]; then
  if [[ -f "$HOME/api_auth" ]]; then
    echo '{"loggedIn":true,"authMethod":"api_key","apiProvider":"firstParty"}'
  else
    echo '{"loggedIn":true,"authMethod":"claude.ai","apiProvider":"firstParty"}'
  fi
  exit 0
fi
printf '%s\n' "$@" > "$HOME/args.txt"
env > "$HOME/env.txt"
pwd > "$HOME/cwd.txt"
"""


def _setup(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    shutil.copy(LAUNCHER, root / "start_cheap.sh")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(home)}
    return root, home, env


def _start(root, env, *args, cwd=None):
    return subprocess.run(["bash", str(root / "start_cheap.sh"), *args], cwd=cwd or root.parent,
                          env=env, capture_output=True, text=True)


def test_launcher_is_executable_and_parses():
    assert os.access(LAUNCHER, os.X_OK)
    assert subprocess.run(["bash", "-n", str(LAUNCHER)]).returncode == 0


def test_without_a_trait_it_opens_a_haiku_session_in_the_project_folder(tmp_path):
    root, home, env = _setup(tmp_path)
    run = _start(root, env)
    assert run.returncode == 0, run.stderr
    assert (home / "args.txt").read_text().splitlines() == ["--model", "claude-haiku-5-5"]
    child_env = (home / "env.txt").read_text().splitlines()
    for var in ALIASES:
        assert f"{var}=claude-haiku-5-5" in child_env, var
    assert (home / "cwd.txt").read_text().strip() == str(root)


def test_a_trait_starts_the_cheap_run_at_once(tmp_path):
    root, home, env = _setup(tmp_path)
    assert _start(root, env, "Hypocotyl Length in Arabidopsis").returncode == 0
    args = (home / "args.txt").read_text().splitlines()
    assert args == ["--model", "claude-haiku-5-5", "/run-flashp-economy Hypocotyl Length in Arabidopsis"]


def test_model_can_be_changed_and_a_bad_one_is_refused(tmp_path):
    root, home, env = _setup(tmp_path)
    assert _start(root, env, "--model", "claude-haiku-4-5", "Stay Green in Sorghum").returncode == 0
    args = (home / "args.txt").read_text().splitlines()
    assert args[:2] == ["--model", "claude-haiku-4-5"]
    assert "ANTHROPIC_DEFAULT_OPUS_MODEL=claude-haiku-4-5" in (home / "env.txt").read_text()
    (home / "args.txt").unlink()
    for extra in (["--model"], ["--model", "haiku; rm -rf x"], ["a", "b"]):
        assert _start(root, env, *extra).returncode == 2, extra
    assert not (home / "args.txt").exists()


def test_it_sets_the_same_variables_as_the_headless_launcher():
    names = lambda path: set(re.findall(r"\b(ANTHROPIC_DEFAULT_[A-Z]+_MODEL|CLAUDE_CODE_SUBAGENT_MODEL)=",
                                        path.read_text(encoding="utf-8")))
    assert names(LAUNCHER) == names(ROOT / "run_headless.sh") == set(ALIASES)


def test_economy_session_refuses_api_authentication(tmp_path):
    root, home, env = _setup(tmp_path)
    (home / "api_auth").write_text("api")
    run = _start(root, env)
    assert run.returncode == 2
    assert "subscription authentication" in run.stderr
    assert not (home / "args.txt").exists()
