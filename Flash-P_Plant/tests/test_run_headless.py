"""Plan 4 Task 5: the headless launcher (addendum §2 item 7).

A fake `claude` on PATH stands in for the CLI: it records its arguments and environment,
creates a run folder the way /run-flashp Step 0 does, and prints stream-json events."""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "run_headless.sh"

FAKE_CLAUDE = r"""#!/usr/bin/env bash
if [[ "$1" == auth && "$2" == status ]]; then
  if [[ -f "$HOME/api_auth" ]]; then
    echo '{"loggedIn":true,"authMethod":"api_key","apiProvider":"firstParty"}'
  else
    echo '{"loggedIn":true,"authMethod":"claude.ai","apiProvider":"firstParty"}'
  fi
  exit 0
fi
cat > "$HOME/stdin.txt"
printf '%s\n' "$@" > "$HOME/args.txt"
env > "$HOME/env.txt"
mkdir -p networks/Stay_Green/data
net=networks/Stay_Green
if [[ "$2" == *"Run folder: "* ]]; then
    net=${2##*Run folder: }
    net=${net%)}
fi
mode=trim
[[ "$2" == /run-flashp-economy* ]] && mode=cheap
echo "{\"type\":\"assistant\",\"path\":\"$net/data/\"}"
if [[ ! -f "$HOME/incomplete" ]]; then
    mkdir -p "$net"/{network,validation,refinement,supplementary/Fig_Data}
    echo '{"nodes":[{"id":"Trait"}],"edges":[]}' > "$net/network/network.json"
    echo "{\"run_mode\":\"$mode\",\"current_step\":6}" > "$net/pipeline_manifest.json"
    echo '{"validated":true}' > "$net/validation/validator_verification.json"
    echo '{"verified":true}' > "$net/refinement/refinement_verification.json"
    echo 'fit' > "$net/supplementary/Fig_Data/network_summary.csv"
    echo '<html>Studio</html>' > networks/Flash-P_Studio.html
fi
echo '{"type":"system","subtype":"init","session_id":"sess-1"}'
echo 'not json'
echo '{"type":"system","subtype":"compact_boundary"}'
echo '{"type":"system","subtype":"compact_boundary"}'
echo '{"type":"result","subtype":"success","is_error":false,"total_cost_usd":12.5,"num_turns":321,"duration_ms":3600000,"permission_denials":[{"tool_name":"Bash","tool_input":{"command":"rm x"}}],"result":"All steps completed."}'
exit "$(cat "$HOME/fake_exit" 2>/dev/null || echo 0)"
"""


def _setup(tmp_path):
    root = tmp_path / "root"
    (root / ".claude").mkdir(parents=True)
    shutil.copy(ROOT / ".claude" / "run_settings.json", root / ".claude" / "run_settings.json")
    shutil.copy(LAUNCHER, root / "run_headless.sh")
    shutil.copy(ROOT / "run_completion.py", root)
    (root / "networks").mkdir()
    (root / "networks" / "Flash-P_Studio.html").write_text("<html></html>")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(home),
           "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "parent"}
    return root, home, env


def _launch(root, env, *args):
    return subprocess.run(["bash", str(root / "run_headless.sh"), *args], cwd=root, env=env,
                          capture_output=True, text=True)


def test_launcher_is_executable_and_parses():
    assert os.access(LAUNCHER, os.X_OK)
    assert subprocess.run(["bash", "-n", str(LAUNCHER)]).returncode == 0
    text = LAUNCHER.read_text()
    assert "env -i" in text and "--dangerously-skip-permissions" not in text
    assert "bypassPermissions" not in text


def test_a_run_records_meta_and_passes_the_right_flags(tmp_path):
    root, home, env = _setup(tmp_path)
    run = _launch(root, env, "Stay Green in Sorghum", "sorghum_1", "--budget", "40")
    assert run.returncode == 0, run.stderr
    args = (home / "args.txt").read_text().splitlines()
    assert args[:2] == ["-p", "/run-flashp Stay Green in Sorghum"]
    for flag in ("--settings", ".claude/run_settings.json", "--permission-mode", "dontAsk",
                 "--output-format", "stream-json", "--verbose", "--max-budget-usd", "40"):
        assert flag in args, flag
    child_env = (home / "env.txt").read_text()
    assert "CLAUDECODE" not in child_env and "CLAUDE_CODE_SESSION_ID" not in child_env
    assert "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1" in child_env.splitlines()

    meta = json.loads((root / "runs" / "sorghum_1" / "run_meta.json").read_text())
    assert meta["exit_status"] == 0 and meta["is_error"] is False
    assert meta["provider"] == "claude"
    assert json.loads((root / "networks/Stay_Green/execution-provider.json").read_text()) == {
        "provider": "claude", "mode": "trim", "configuration": "standard", "runId": "sorghum_1"
    }
    assert meta["total_cost_usd"] == 12.5 and meta["num_turns"] == 321
    assert meta["compactions"] == 2 and meta["session_id"] == "sess-1"
    assert meta["networks_created"] == ["Stay_Green"]
    assert meta["budget_usd"] == 40.0 and meta["smoke"] is False
    assert len(meta["permission_denials"]) == 1
    assert meta["final_reply"] == "All steps completed."
    assert (root / "runs" / "sorghum_1" / "run_transcript.jsonl").exists()


def test_a_failed_child_is_reported_and_its_status_returned(tmp_path):
    root, home, env = _setup(tmp_path)
    (home / "fake_exit").write_text("3")       # env -i drops any env var; HOME survives
    run = _launch(root, env, "Stay Green in Sorghum", "sorghum_1")
    assert run.returncode == 3
    meta = json.loads((root / "runs" / "sorghum_1" / "run_meta.json").read_text())
    assert meta["exit_status"] == 3 and meta["budget_usd"] is None


def test_smoke_mode_sends_the_smoke_prompt(tmp_path):
    root, home, env = _setup(tmp_path)
    run = _launch(root, env, "-", "smoke_1", "--smoke")
    assert run.returncode == 0, run.stderr
    args = (home / "args.txt").read_text().splitlines()
    assert args[0] == "-p" and "best_model.py" in args[1]
    assert json.loads((root / "runs" / "smoke_1" / "run_meta.json").read_text())["smoke"] is True


def test_an_existing_label_or_a_bad_label_is_refused(tmp_path):
    root, home, env = _setup(tmp_path)
    (root / "runs" / "sorghum_1").mkdir(parents=True)
    assert _launch(root, env, "Stay Green in Sorghum", "sorghum_1").returncode == 2
    assert _launch(root, env, "Stay Green in Sorghum", "../escape").returncode == 2
    assert _launch(root, env, "only-one-arg").returncode == 2


def test_a_non_numeric_budget_is_refused_before_anything_runs(tmp_path):
    root, home, env = _setup(tmp_path)
    run = _launch(root, env, "Stay Green in Sorghum", "budget_1", "--budget", "forty")
    assert run.returncode == 2
    assert not (root / "runs" / "budget_1").exists()
    assert not (home / "args.txt").exists()          # claude was never invoked


def test_a_local_settings_file_is_refused(tmp_path):
    root, home, env = _setup(tmp_path)
    (root / ".claude" / "settings.local.json").write_text("{}")
    run = _launch(root, env, "Stay Green in Sorghum", "local_1")
    assert run.returncode == 2
    assert "settings.local.json" in run.stderr
    assert not (root / "runs" / "local_1").exists()


def test_the_child_receives_empty_stdin_regardless_of_the_launcher_s_own(tmp_path):
    root, home, env = _setup(tmp_path)
    proc = subprocess.run(["bash", str(root / "run_headless.sh"), "Stay Green in Sorghum",
                           "stdin_1"], cwd=root, env=env, capture_output=True, text=True,
                          input="leftover parent stdin\n")
    assert proc.returncode == 0, proc.stderr
    assert (home / "stdin.txt").read_text() == ""


def test_a_concurrent_runs_folder_is_not_taken_as_this_runs(tmp_path):
    """Three runs launched together each saw the others' new folders appear in networks/;
    the run's own folder is the one its transcript works in."""
    root, home, env = _setup(tmp_path)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(FAKE_CLAUDE.replace(
        "mkdir -p networks/Stay_Green/data\n",
        "mkdir -p networks/Stay_Green/data networks/Other_Trait/data\n"
        "echo '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"input\":"
        "{\"command\":\"python3 Agent/shared/lit_search.py networks/Stay_Green/ q\"}}]}}'\n"))
    run = _launch(root, env, "Stay Green in Sorghum", "sorghum_1")
    assert run.returncode == 0, run.stderr
    meta = json.loads((root / "runs" / "sorghum_1" / "run_meta.json").read_text())
    assert meta["networks_created"] == ["Stay_Green"]
    assert meta["networks_appeared"] == ["Other_Trait", "Stay_Green"]


def test_trim_mode_sends_the_trim_command_and_records_it(tmp_path):
    root, home, env = _setup(tmp_path)
    run = _launch(root, env, "Stay Green in Sorghum", "sorghum_trim", "--mode", "trim")
    assert run.returncode == 0, run.stderr
    args = (home / "args.txt").read_text().splitlines()
    assert args[:2] == ["-p", "/run-flashp Stay Green in Sorghum"]
    meta = json.loads((root / "runs" / "sorghum_trim" / "run_meta.json").read_text())
    assert meta["mode"] == "trim"


def test_standard_is_the_default_mode(tmp_path):
    root, home, env = _setup(tmp_path)
    assert _launch(root, env, "Stay Green in Sorghum", "sorghum_standard").returncode == 0
    meta = json.loads((root / "runs" / "sorghum_standard" / "run_meta.json").read_text())
    assert meta["mode"] == "trim"


def test_a_bad_mode_is_refused(tmp_path):
    root, home, env = _setup(tmp_path)
    for extra in (["--mode", "fast"], ["--mode", "max"], ["--mode"], ["--mode", "trim", "--mode", "max"]):
        run = _launch(root, env, "Stay Green in Sorghum", "bad_" + str(len(extra)), *extra)
        assert run.returncode == 2, (extra, run.stderr)
        assert not (home / "args.txt").exists()


def test_all_model_points_every_alias_at_one_model(tmp_path):
    root, home, env = _setup(tmp_path)
    run = _launch(root, env, "Stay Green in Sorghum", "haiku_1", "--mode", "trim",
                  "--all-model", "claude-haiku-5-5")
    assert run.returncode == 0, run.stderr
    args = (home / "args.txt").read_text().splitlines()
    assert args[args.index("--model") + 1] == "claude-haiku-5-5"
    child_env = (home / "env.txt").read_text().splitlines()
    for var in ("ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
                "ANTHROPIC_DEFAULT_HAIKU_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL"):
        assert f"{var}=claude-haiku-5-5" in child_env, var
    meta = json.loads((root / "runs" / "haiku_1" / "run_meta.json").read_text())
    assert meta["all_model"] == "claude-haiku-5-5"


def test_without_all_model_no_model_is_forced(tmp_path):
    root, home, env = _setup(tmp_path)
    assert _launch(root, env, "Stay Green in Sorghum", "plain_1").returncode == 0
    assert "--model" not in (home / "args.txt").read_text().splitlines()
    assert "ANTHROPIC_DEFAULT_OPUS_MODEL" not in (home / "env.txt").read_text()
    meta = json.loads((root / "runs" / "plain_1" / "run_meta.json").read_text())
    assert meta["all_model"] is None


def test_a_bad_all_model_is_refused(tmp_path):
    root, home, env = _setup(tmp_path)
    for extra in (["--all-model"], ["--all-model", "haiku; rm -rf x"]):
        assert _launch(root, env, "Stay Green in Sorghum", "bad_m", *extra).returncode == 2
    assert not (home / "args.txt").exists()


def test_cheap_mode_sends_the_cheap_command_and_forces_no_model(tmp_path):
    """The command alone must put every agent on Haiku (that is what an interactive user runs), so
    --mode cheap adds no --model or alias variables unless --all-model is also given."""
    root, home, env = _setup(tmp_path)
    run = _launch(root, env, "Stay Green in Sorghum", "sorghum_cheap", "--mode", "cheap")
    assert run.returncode == 0, run.stderr
    args = (home / "args.txt").read_text().splitlines()
    assert args[:2] == ["-p", "/run-flashp-economy Stay Green in Sorghum"]
    assert "--model" not in args
    assert "ANTHROPIC_DEFAULT_OPUS_MODEL" not in (home / "env.txt").read_text()
    meta = json.loads((root / "runs" / "sorghum_cheap" / "run_meta.json").read_text())
    assert meta["mode"] == "cheap" and meta["all_model"] is None


def test_from_step2_makes_the_rebuild_folder_and_tells_the_orchestrator(tmp_path):
    import site
    root, home, env = _setup(tmp_path)
    # the launcher runs run_folder.py itself; with HOME moved, point Python at the real user site
    env["PYTHONPATH"] = site.getusersitepackages()
    shutil.copytree(ROOT / "Agent" / "shared", root / "Agent" / "shared",
                    ignore=shutil.ignore_patterns("__pycache__"))
    src = root / "networks" / "Stay_Green_Sbi__trim_20261015-0427"
    (src / "data" / "_step1_snapshot").mkdir(parents=True)
    edges = [{"eid": "E1", "s": "A", "t": "Stay_Green", "x": 1}]
    (src / "pipeline_manifest.json").write_text(json.dumps({"metadata": {"species": "Sorghum bicolor"}}))
    for rel, doc in (("curated_edges.json", {"metadata": {}, "nodes": {}, "edges": edges}),
                     ("_step1_snapshot/curated_edges.json", {"edges": edges}),
                     ("literature_judge_report.json", {"added_summary": {"edges": 0}}),
                     ("evidence.json", {"edges": [{"eid": "E1"}], "perturbations": []}),
                     ("holdout.json", {"held_out": []})):
        (src / "data" / rel).write_text(json.dumps(doc))
    r = _launch(root, env, "Stay Green in Sorghum", "rb1", "--mode", "trim",
                "--from-step2", "networks/Stay_Green_Sbi__trim_20261015-0427")
    assert r.returncode == 0, r.stderr
    prompt = (home / "args.txt").read_text().splitlines()[1]
    assert prompt.startswith("/run-flashp Stay Green in Sorghum (rebuild from Step 2 in Run folder: networks/Stay_Green_Sbi__trim_")
    new = Path(prompt.rsplit("Run folder: ", 1)[1].rstrip(")"))
    assert (root / new / "data" / "holdout.json").exists()
    assert json.loads((root / new / "rebuilt_from.json").read_text())["start_step"] == 2
    meta = json.loads((root / "runs" / "rb1" / "run_meta.json").read_text())
    assert meta["rebuilt_from"] == "networks/Stay_Green_Sbi__trim_20261015-0427"


def test_from_step2_refuses_a_source_without_step_1_6(tmp_path):
    root, home, env = _setup(tmp_path)
    r = _launch(root, env, "Stay Green in Sorghum", "rb2", "--from-step2", "networks/missing")
    assert r.returncode == 2 and not (home / "args.txt").exists()


def test_headless_refuses_api_authentication_before_creating_run(tmp_path):
    root, home, env = _setup(tmp_path)
    (home / "api_auth").write_text("api")
    result = _launch(root, env, "Grain size in Oryza sativa", "api_auth", "--mode", "trim")
    assert result.returncode == 2
    assert "subscription authentication" in result.stderr
    assert not (root / "runs" / "api_auth").exists()
    assert not (home / "args.txt").exists()


def test_economy_public_mode_uses_native_cheap_metadata(tmp_path):
    root, home, env = _setup(tmp_path)
    run = _launch(root, env, "Grain size in Oryza sativa", "rice_economy", "--mode", "economy")
    assert run.returncode == 0, run.stderr
    assert (home / "args.txt").read_text().splitlines()[:2] == ["-p", "/run-flashp-economy Grain size in Oryza sativa"]
    assert json.loads((root / "runs/rice_economy/run_meta.json").read_text())["mode"] == "cheap"

def test_success_without_verified_outputs_fails(tmp_path):
    root, home, env = _setup(tmp_path)
    (home / "incomplete").touch()
    result = _launch(root, env, "Test trait", "partial")
    meta = json.loads((root / "runs/partial/run_meta.json").read_text())
    assert result.returncode == 1 and meta["is_error"]
    assert meta["networks_created"] == []
    assert not (root / "networks/Stay_Green/execution-provider.json").exists()
