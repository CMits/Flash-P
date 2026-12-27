"""Plan 4 Task 5: the run-only permission settings (addendum §2 item 6, Q5).

Every script command the instructions tell an agent to run must be allowed, or the
headless run hits a denial that looks like a pipeline failure. Nothing that edits the
instructions, git or the settings may be allowed."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "instruction_lint"))
import lint  # noqa: E402

SETTINGS = ROOT / ".claude" / "run_settings.json"
INLINE_CMD = re.compile(r"`((?:python3?|bash) [^`]+)`")


def _settings():
    return json.loads(SETTINGS.read_text(encoding="utf-8"))


def _rule_regex(rule_body: str) -> re.Pattern:
    """Claude Code Bash rule body -> regex: `*` matches anything; a trailing `:*` is the
    legacy prefix form."""
    body = rule_body[:-2] + "*" if rule_body.endswith(":*") else rule_body
    return re.compile("^" + ".*".join(re.escape(p) for p in body.split("*")) + "$")


def _bash_rules(kind: str):
    out = []
    for rule in _settings()["permissions"][kind]:
        m = re.fullmatch(r"Bash\((.*)\)", rule)
        if m:
            out.append(_rule_regex(m.group(1)))
    return out


def _allowed(cmd: str) -> bool:
    return any(r.match(cmd) for r in _bash_rules("allow"))


def _instruction_commands():
    """(file, command) for every python/bash command in a code fence or inline code span."""
    found = []
    for rel in lint.INSTRUCTION_FILES:
        in_fence = False
        for line in (ROOT / rel).read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence and re.match(r"(python3?|bash) ", s):
                found.append((rel, s.split(" #")[0].strip()))
            elif not in_fence:
                found += [(rel, m.group(1).strip()) for m in INLINE_CMD.finditer(line)
                          if len(m.group(1).split()) >= 3]      # "`python -c`" is a mention
    return found


def test_mode_is_dont_ask_and_nothing_bypasses():
    s = _settings()
    assert s["permissions"]["defaultMode"] == "dontAsk"
    text = SETTINGS.read_text(encoding="utf-8")
    assert "bypassPermissions" not in text and "dangerously" not in text


def test_every_instruction_command_is_allowed():
    cmds = _instruction_commands()
    assert len(cmds) >= 20, cmds                       # the corpus names many script runs
    # <NET> is always networks/<folder> in a run (run_folder.py)
    missing = sorted({c for _f, c in cmds if not _allowed(c.replace("<NET>", "networks/X"))})
    assert missing == [], missing


def test_each_python_form_is_allowed():
    for cmd in ("python Agent/shared/verify_evidence.py networks/X --apply",
                "python3 Agent/shared/check_network_structure.py networks/X --dry-run",
                "python Agent/shared/network_to_studio.py networks --no-open",
                'python -c "import json;print(1)"'):
        assert _allowed(cmd), cmd
    assert _allowed('echo "EXIT=0"')


def test_long_steps_stay_in_the_foreground():
    env = _settings()["env"]
    assert env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    assert int(env["BASH_DEFAULT_TIMEOUT_MS"]) >= 1800000
    assert int(env["BASH_MAX_TIMEOUT_MS"]) >= int(env["BASH_DEFAULT_TIMEOUT_MS"])


def test_runs_neither_read_nor_write_auto_memory():
    """Auto-memory is keyed by the git root, so a run shares the developer's memory folder:
    the Days to Heading run wrote a tooling note there and the Tiller Number run read it."""
    assert _settings()["autoMemoryEnabled"] is False


def test_tools_needed_by_the_pipeline_are_allowed():
    allow = set(_settings()["permissions"]["allow"])
    for tool in ("Read", "Glob", "Grep", "WebSearch", "WebFetch", "Agent", "Task",
                 "Write(networks/**)", "Edit(networks/**)"):
        assert tool in allow, tool


def test_commands_denied_in_sorghum_2_are_now_allowed():
    """Checks each command piece against the allow/deny rules as globs (``_allowed`` /
    ``_rule_regex`` above), which is not how Claude Code evaluates a compound command (it
    matches the whole compound string, and a single denied piece can deny the lot). Passing
    this test is not proof that a compound command built from these pieces actually runs;
    see the "Plan 4 run fix R2" changelog entry for the tomato run's counter-example (the
    compound snapshot form was still denied and the judge fell back to the Write tool)."""
    for cmd in ("cd networks/X/data",
                "mkdir -p _step1_snapshot",
                "cp curated_edges.json perturbation_dataset.json _step1_snapshot/",
                "python3 - <<'EOF'",
                "python3 /home/u/Flash-P_trim3/Flash-P_Plant/Agent/shared/flashp_version.py --bare",
                "xargs -I {} basename {}",
                "basename x.csv"):
        assert _allowed(cmd), cmd


def test_instructions_git_and_settings_are_protected():
    deny = set(_settings()["permissions"]["deny"])
    for rule in ("Bash(git *)", "Bash(rm -rf *)",
                 "Edit(CLAUDE.md)", "Write(CLAUDE.md)",
                 "Edit(Agent/**)", "Write(Agent/**)",
                 "Edit(.claude/**)", "Write(.claude/**)"):
        assert rule in deny, rule
    for cmd in ("git commit -m x", "rm -rf networks"):
        assert not _allowed(cmd), cmd


def test_agent_written_scripts_and_isolated_python_are_allowed():
    """rice_grain_size_trim_1 stopped at Step 3: PERTURBATION wrote its mapping script under
    `<NET>/data/` and running it was denied (the type-1 run hit the same denial and got round
    it). 16 denials in the type-1 run were `python -I` forms."""
    for cmd in ("python3 networks/Grain_Size/data/_explore.py",
                "python networks/Grain_Size/data/_reconcile_step3.py",
                'python3 -I -c "import json;print(1)"',
                'python -I -c "import json;print(1)"',
                "python3 -I - <<'E'",
                "python -I - <<'E'"):
        assert _allowed(cmd), cmd


def test_agent_scripts_with_arguments_isolated_or_absolute_are_allowed():
    """rice_grain_size_trim_2: the BUILDER's `_build_network.py` was denied when given an
    argument or an absolute path, and PERTURBATION's helper when run with `python -I`."""
    net = "networks/Grain_Size_Osa__trim_20261008-1624"
    abs_net = "/home/u/Flash-P_trim3/Flash-P_Plant/" + net
    for cmd in (f"python3 {net}/network/_build_network.py {net}",
                f"python {abs_net}/network/_build_network.py {net}",
                f"python3 {net}/data/_list_tests.py {net}",
                f"python3 -I {net}/data/_list_tests.py {net}",
                f"python -I {net}/data/_list_tests.py {net}",
                f"python3 -I {abs_net}/data/_list_tests.py {abs_net}"):
        assert _allowed(cmd), cmd
    for cmd in ("python3 /tmp/evil.py", "python3 -I /tmp/x.py"):
        assert not _allowed(cmd), cmd


def test_shared_scripts_with_python_isolated_are_allowed():
    """rice_grain_size_trim_3 and _trim_4: `python -I Agent/shared/<script>` was denied (the `-I`
    stops it matching `python Agent/shared/*`)."""
    net = "networks/Grain_Size_Osa__trim_20261008-1936"
    for cmd in (f"python -I Agent/shared/linking_check.py {net} --batch 5/8",
                "python3 -I Agent/shared/flashp_version.py --bare",
                f"python3 -I Agent/shared/validate_schema.py {net}/data/reconciled_perturbation_dataset.json",
                "python3 -I /home/u/Flash-P_trim3/Flash-P_Plant/Agent/shared/flashp_version.py --bare"):
        assert _allowed(cmd), cmd
    assert not _allowed("python3 -I /tmp/Agent/evil.py")
