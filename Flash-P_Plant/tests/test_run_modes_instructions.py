"""Run modes (spec 2026-10-08-run-modes-design): thin Standard and Economy launchers with legacy aliases, one shared plan,
and no agent file that pins its own effort (a command's effort reaches every subagent that sets none)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN = "Agent/ORCHESTRATOR.md"


def _front(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    assert m, f"{path} has no frontmatter"
    fields = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in fields.items()}, m.group(2)


def test_no_agent_file_sets_effort():
    bad = [p.name for p in (ROOT / ".claude" / "agents").glob("*.md") if "effort" in _front(
        p.relative_to(ROOT).as_posix())[0]]
    assert not bad, bad


def test_standard_launcher_is_thin_and_pins_sonnet_medium():
    front, body = _front(".claude/commands/run-flashp.md")
    assert front["model"] == "sonnet" and front["effort"] == "medium"
    assert PLAN in body and "**trim**" in body and "$ARGUMENTS" in body
    assert len(body.encode()) < 1024


def test_the_plan_holds_the_execution_steps():
    text = (ROOT / PLAN).read_text(encoding="utf-8")
    for must in ("## Run mode", "## Execution plan", "run_folder.py <phenotype_node> \"<species binomial>\" --mode <max|trim|cheap>",
                 "prints `Run folder: <path>`", "never as `NAME=value`", "Run it once per run; a resumed run keeps the `<NET>`",
                 "State both in your first reply",
                 "job **finish**",
                 "Run every script in the foreground", "never end your reply to wait",
                 "Begin with Step 0 now."):
        assert must in text, must
    assert "$ARGUMENTS" not in text


def test_trim_launcher_is_thin_and_pins_sonnet_medium():
    front, body = _front(".claude/commands/run-flashp-trim.md")
    assert front["model"] == "sonnet" and front["effort"] == "medium"
    assert "Pro" in front["description"]
    assert PLAN in body and "**trim**" in body and "$ARGUMENTS" in body
    assert len(body.encode()) < 1024


def test_cheap_launcher_is_thin_and_pins_haiku_medium():
    """2026-10-22: three Haiku-only runs (grain size, days to heading, hypocotyl length) completed
    every step at $1.68-$3.92, on medium effort."""
    front, body = _front(".claude/commands/run-flashp-cheap.md")
    assert front["model"] == "haiku" and front["effort"] == "medium"
    assert "lowest-cost" in front["description"] and "trim" in front["description"]
    assert PLAN in body and "**cheap**" in body and "$ARGUMENTS" in body
    assert len(body.encode()) < 1024


def test_standard_economy_and_legacy_aliases_share_the_plan():
    modes = (("trim", "run-flashp"), ("trim", "run-flashp-trim"),
             ("cheap", "run-flashp-economy"), ("cheap", "run-flashp-cheap"))
    bodies = [_front(f".claude/commands/{name}.md")[1].replace(f"**{mode}**", "**MODE**")
              for mode, name in modes]
    assert all(body == bodies[0] for body in bodies)
    front, _ = _front(".claude/commands/run-flashp-economy.md")
    assert front["model"] == "haiku" and front["effort"] == "medium"


def test_cheap_dispatches_every_subagent_on_haiku():
    """No subagent has the Agent tool, so the orchestrator's dispatch override reaches every one."""
    text = (ROOT / PLAN).read_text(encoding="utf-8")
    assert "| Orchestrator (this thread) | Sonnet | Haiku |" in text
    assert "| Effort, every agent | medium | medium |" in text
    assert "| Every other subagent | its own model | dispatch with `model: haiku` |" in text
    assert "In cheap mode every subagent dispatch in this plan passes `model: haiku`" in text
    assert "(its own model in max and trim; cheap: `model: haiku`)" in text
    assert "Economy for native `cheap`" in text
    for agent in (ROOT / ".claude" / "agents").glob("*.md"):
        tools = _front(agent.relative_to(ROOT).as_posix())[0].get("tools", "")
        assert "Agent" not in tools and "Task" not in tools, agent.name


def test_help_explains_the_modes_and_the_effort_override():
    text = (ROOT / ".claude/commands/run-flashp-help.md").read_text(encoding="utf-8")
    assert "/run-flashp-trim" in text and "/run-flashp-cheap" in text and "CLAUDE_CODE_EFFORT_LEVEL" in text
    assert "start_cheap.sh" in text


def test_export_reports_the_mode():
    assert "run_mode" in (ROOT / "Agent/EXPORT_AGENT.md").read_text(encoding="utf-8")
    assert "Agent/EXPORT_AGENT.md" in (ROOT / ".claude/agents/flashp-export.md").read_text(encoding="utf-8")


def test_claude_md_names_the_launchers():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "/run-flashp-trim" in text and "/run-flashp-cheap" in text and "never set `effort`" in text


def test_the_plan_says_how_to_recover_the_mode():
    """Review: after compaction or a resume the mode is read back from the manifest."""
    text = (ROOT / PLAN).read_text(encoding="utf-8")
    assert "`run_mode` in `<NET>/pipeline_manifest.json`" in text


def test_trim_uses_sonnet_for_assessment_linking_and_upstream_and_opus_for_finish():
    """Use Sonnet for experimental assessment and both directions of mechanistic linking."""
    text = (ROOT / PLAN).read_text(encoding="utf-8")
    assert ("| `flashp-step1-worker`, candidates | its own model (Sonnet) "
            "| dispatch with `model: haiku` |") in text
    assert ("| `flashp-step1-worker`, linking and upstream | its own model (Sonnet) "
            "| dispatch with `model: haiku` |") in text
    plan = text.split("## Execution plan", 1)[1]
    dispatches = [line for line in plan.splitlines() if "`flashp-step1-worker`" in line]
    assert len(dispatches) >= 3
    assert "its own model in max and trim" in dispatches[0]
    assert all("its own model in max and trim" in line for line in dispatches[1:])
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "candidate assessment, linking and upstream workers on Sonnet" in claude
    assert "finish job dispatched on Sonnet" not in claude
    help_ = (ROOT / ".claude/commands/run-flashp-help.md").read_text(encoding="utf-8")
    assert "candidate assessment, linking and upstream workers on Sonnet" in help_ and "finish job on\nSonnet" not in help_


def test_trim_promises_no_window_fit_it_has_not_measured():
    front, _ = _front(".claude/commands/run-flashp-trim.md")
    assert "aims to fit" in front["description"] and "sized for" not in front["description"]
    help_text = (ROOT / ".claude/commands/run-flashp-help.md").read_text(encoding="utf-8")
    assert "to aim for a Claude Pro 5-hour window" in help_text
