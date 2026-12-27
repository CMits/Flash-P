"""Plan 4 Task 4: the run command lists every relabel/removal column, and the project
hook uses python3 (addendum §2 items 3 and 8)."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_run_flashp_final_report_names_tests_removed():
    text = (ROOT / "Agent/ORCHESTRATOR.md").read_text(encoding="utf-8")
    for col in ("tests_relabelled", "tests_removed", "tests_excluded",
                "fit_original_labels", "fit_excluding_flagged"):
        assert f"`{col}`" in text, col


def test_run_command_keeps_steps_in_the_foreground():
    text = (ROOT / "Agent/ORCHESTRATOR.md").read_text(encoding="utf-8")
    assert "Run every script in the foreground" in text
    assert "never end your reply to wait" in text


def test_write_hook_calls_python3():
    settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    commands = [h["command"] for group in settings["hooks"]["PostToolUse"]
                for h in group["hooks"]]
    assert commands == ['python3 "Agent/shared/hook_validate_on_write.py"']
