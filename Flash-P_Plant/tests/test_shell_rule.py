"""Every agent that runs Bash is told the shell forms a hands-off run denies.

The wheat (2026-10-09) and sorghum (2026-10-08) max runs had 23 and 27 permission denials:
for-loops (about half), `VAR=` assignments, scratch files in /tmp, `rm` and `sed -i`, spread
over refinement, the linking workers, perturbation, the builder, both literature agents and
the validator. The rule they had named only `$?` and `>` redirection. Each denial costs a
turn and a retry whoever runs the pipeline, so the shared rule names the forms. Agents with
Bash that omit CLAUDE.md must explicitly read its shell section or their restricted merge protocol.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AGENTS = sorted((ROOT / ".claude" / "agents").glob("flashp-*.md"))

# what the rule must name, as it is written in CLAUDE.md and in the agent files
NAMED = ("`for`/`while` loops", "`VAR=…` assignments", "`/tmp`", "`rm`", "`sed -i`",
         "`<NET>/scratch/", "python3 -I <NET>/scratch/", "`$?`", "redirection")


def _front(path):
    return path.read_text(encoding="utf-8").split("---")[1]


def test_claude_md_names_every_denied_form():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    missing = [s for s in NAMED if s not in text]
    assert not missing, missing


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.stem)
def test_an_agent_that_runs_bash_without_claude_md_carries_the_rule(path):
    front = _front(path)
    tools = next(l for l in front.splitlines() if l.startswith("tools:"))
    if "Bash" not in tools or "omitClaudeMd: true" not in front:
        pytest.skip("no Bash, or CLAUDE.md is loaded")
    text = path.read_text(encoding="utf-8")
    if path.stem == "flashp-merge-repair":
        assert "Agent/MERGE_REPAIR_AGENT.md" in text
        assert "restricted merge-repair command protocol" in text
        return
    assert "Shell commands section of `CLAUDE.md`" in text
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    missing = [s for s in NAMED if s not in text]
    assert not missing, missing


def test_refinement_puts_one_off_scripts_in_scratch():
    """Refinement saved helpers under refinement/_scripts/, which the run cannot execute."""
    text = (ROOT / "Agent" / "REFINEMENT_AGENT.md").read_text(encoding="utf-8")
    assert "<NET>/scratch/" in text


def test_no_instruction_recommends_a_heredoc_script():
    """2026-10-09 trim run: a `python3 - <<'PY'` script with a quoted string inside braces
    (`{'a','b'}`, `{"k": 1}`, `{x['id']: x ...}`) is denied, whatever the allow rules; the
    perturbation agent stopped on it and the run ended at Step 3."""
    files = [ROOT / "CLAUDE.md", *(ROOT / "Agent").glob("*_AGENT.md"), *AGENTS]
    offenders = [f.name for f in files if "python3 - <<" in f.read_text(encoding="utf-8")]
    assert not offenders, offenders


def test_run_settings_allow_scratch_scripts():
    import json
    allow = json.loads((ROOT / ".claude" / "run_settings.json").read_text())["permissions"]["allow"]
    assert "Bash(python3 -I networks/*/scratch/*.py*)" in allow
    assert not any("scratch" in r for r in allow if not r.startswith("Bash(python"))
