"""repair_guard.py: the PreToolUse hook that keeps the merge repair agent inside its work folder
(networks/Repair_*/, named by FLASHP_REPAIR_WORK), run as Claude Code runs it: from the project
folder, the hook event as JSON on stdin, exit 2 = refused."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "Agent" / "shared" / "repair_guard.py"
SETTINGS = ROOT / ".claude" / "repair_settings.json"


@pytest.fixture
def project(tmp_path):
    """A project folder (Agent/ and .claude/ linked to the real ones, so the guard runs from it
    as the hook does) with a work folder, another work folder, a source run, a merged folder
    and run folders outside networks/."""
    proj = tmp_path / "proj"
    for rel in ("networks/Repair_Oryza__x/data/repair_targets.json",
                "networks/Repair_Oryza__x/data/holdout.json",          # the work folder's own
                "networks/Repair_Oryza__x/data/repair_marker.json",
                "networks/Repair_Oryza__y/data/repair_marker.json",    # another merge's
                "networks/Repair_Oryza__y/data/repair_targets.json",
                "networks/TN_run/data/holdout.json",
                "networks/Merged_Oryza__x/data/reconciled_perturbation_dataset.json",
                # a run kept outside networks/ (Ruling AM)
                "networks_sorghum_tiller/X/data/holdout.json",
                "networks_sorghum_tiller/X/data/reconciled_perturbation_dataset.json",
                "archive/Y/run_meta.json", "archive/Y/data/tests.json",
                # an old run without holdout.json or run_meta.json: no marker to find
                "networks_archive/Old_run/data/reconciled_perturbation_dataset.json",
                "CLAUDE.md", "run_merge.sh", "tests/test_x.py"):
        (proj / rel).parent.mkdir(parents=True, exist_ok=True)
        (proj / rel).write_text("{}")
    for name in ("Agent", ".claude"):
        (proj / name).symlink_to(ROOT / name, target_is_directory=True)
    return proj


UNSET = object()
W = "networks/Repair_Oryza__x"


def _hook(proj, tool, work=None, **tool_input):
    """The guard on one event. ``work``: FLASHP_REPAIR_WORK (default the fixture's work
    folder; UNSET leaves it out)."""
    event = {"hook_event_name": "PreToolUse", "cwd": str(proj), "tool_name": tool,
             "tool_input": tool_input}
    env = {k: v for k, v in os.environ.items() if k != "FLASHP_REPAIR_WORK"}
    if work is not UNSET:
        env["FLASHP_REPAIR_WORK"] = str(work or proj / "networks" / "Repair_Oryza__x")
    return subprocess.run([sys.executable, "-I", str(proj / "Agent" / "shared" / "repair_guard.py")],
                          input=json.dumps(event), capture_output=True, text=True, cwd=proj,
                          env=env)


def _refused(r):
    return r.returncode == 2 and "refused" in r.stderr


@pytest.mark.parametrize("path", [
    "networks/TN_run/data/holdout.json",                                  # a source run
    "networks/Merged_Oryza__x/data/reconciled_perturbation_dataset.json",  # the merged folder
    "networks/Repair_Oryza__x/../TN_run/data/holdout.json",               # escape by ..
    "networks/Repair_Oryza__x/../Merged_Oryza__x/data",
    "networks",
])
@pytest.mark.parametrize("tool", ["Read", "Write", "Edit"])
def test_paths_outside_the_work_folder_are_refused(project, tool, path):
    assert _refused(_hook(project, tool, file_path=path))


def test_absolute_path_is_refused(project):
    target = project / "networks" / "TN_run" / "data" / "holdout.json"
    assert _refused(_hook(project, "Read", file_path=str(target)))


def test_symlink_out_of_the_work_folder_is_refused(project):
    work = project / "networks" / "Repair_Oryza__x"
    (work / "data" / "peek.json").symlink_to(project / "networks" / "TN_run" / "data" / "holdout.json")
    (work / "src").symlink_to(project / "networks" / "TN_run", target_is_directory=True)
    assert _refused(_hook(project, "Read", file_path=str(work / "data" / "peek.json")))
    assert _refused(_hook(project, "Read", file_path="networks/Repair_Oryza__x/src/data/holdout.json"))


@pytest.mark.parametrize("tool", ["Read", "Write", "Edit"])
def test_work_folder_is_allowed(project, tool):
    rel = "networks/Repair_Oryza__x/data/repair_targets.json"
    assert _hook(project, tool, file_path=rel).returncode == 0
    assert _hook(project, tool, file_path=str(project / rel)).returncode == 0
    new = "networks/Repair_Oryza__x/refinement/iteration_1/fixes_applied.json"   # not yet written
    assert _hook(project, tool, file_path=new).returncode == 0


@pytest.mark.parametrize("path", ["Agent/REFINEMENT_AGENT.md", ".claude/agents/flashp-evidence-reader.md", "Agent/EVIDENCE_READER_AGENT.md",
                                  "CLAUDE.md"])
def test_agent_docs_are_readable_not_writable(project, path):
    assert _hook(project, "Read", file_path=path).returncode == 0
    assert _hook(project, "Read", file_path=str(project / path)).returncode == 0
    for tool in ("Write", "Edit"):
        assert _refused(_hook(project, tool, file_path=path))
    assert _hook(project, "WebSearch", query="IPA1 D53 promoter").returncode == 0


@pytest.mark.parametrize("path", [
    "run_merge.sh", "tests/test_x.py", ".claude/repair_settings.json", "/etc/hostname",
    # Item 4: an old run folder no marker identifies, and another merge's work folder
    "networks_archive/Old_run/data/reconciled_perturbation_dataset.json",
    "networks/Repair_Oryza__y/data/repair_targets.json",
])
@pytest.mark.parametrize("tool", ["Read", "Write", "Edit"])
def test_paths_outside_the_allow_list_are_refused(project, tool, path):
    assert _refused(_hook(project, tool, file_path=path))


def test_without_the_work_folder_only_agent_docs_are_read(project):
    """FLASHP_REPAIR_WORK unset: nothing under networks*/ is read, nothing is written."""
    r = _hook(project, "Read", work=UNSET, file_path=f"{W}/data/repair_targets.json")
    assert _refused(r) and "FLASHP_REPAIR_WORK" in r.stderr
    assert _refused(_hook(project, "Write", work=UNSET, file_path=f"{W}/data/x.json"))
    assert _refused(_hook(project, "Bash", work=UNSET,
                          command=f"python3 Agent/shared/merge_repair.py decide {W} 1"))
    assert _hook(project, "Read", work=UNSET, file_path="Agent/REFINEMENT_AGENT.md").returncode == 0


@pytest.mark.parametrize("work", ["networks/TN_run", "networks/Repair_Oryza__z", "{proj}/archive/Y"])
def test_a_work_variable_that_is_not_a_work_folder_fails_closed(project, work):
    """A FLASHP_REPAIR_WORK that is relative, not a Repair_* folder or has no repair marker
    refuses every call, the agent's own docs included."""
    r = _hook(project, "Read", work=work.format(proj=project), file_path="Agent/REFINEMENT_AGENT.md")
    assert _refused(r) and "FLASHP_REPAIR_WORK" in r.stderr


@pytest.mark.parametrize("tool, tool_input", [
    ("Glob", {"pattern": "**/*.json"}),                          # no path: the project folder
    ("Glob", {"pattern": "../TN_run/**", "path": W}),
    ("Grep", {"pattern": "T00", "path": "networks"}),
    ("NotebookEdit", {"notebook_path": "Agent/x.ipynb"}),
])
def test_glob_grep_and_notebook_follow_the_allow_list(project, tool, tool_input):
    assert _refused(_hook(project, tool, **tool_input))


def test_glob_and_grep_in_the_work_folder_are_allowed(project):
    assert _hook(project, "Grep", pattern="T00", path=W).returncode == 0
    assert _hook(project, "Glob", pattern="data/*.json", path=W).returncode == 0



@pytest.mark.parametrize("command", [
    "python3 Agent/shared/evidence_prepare.py networks/TN_run --only-new",
    "python3 Agent/shared/snapshot_iteration.py networks/Merged_Oryza__x next",
    "python3 Agent/shared/check_network_structure.py networks/Repair_Oryza__x/../TN_run --dry-run",
    "python3 Agent/shared/lit_search.py networks/TN_run 'IPA1 D53'",
    "python3 Agent/shared/evidence_compare.py --out=networks/TN_run/x.json networks/Repair_Oryza__x",
    "python3 Agent/shared/lit_search.py $(echo networks/TN_run) q",
    "python3 Agent/shared/lit_search.py 'unclosed",
    # the re-review's bypasses (Ruling AL)
    f"cd {W} && sort ../TN_run/data/holdout.json",
    "cd networks; sort TN_run/data/holdout.json",
    "sort <networks/TN_run/data/holdout.json",
    "sort<networks/TN_run/data/holdout.json",
    f"python3 Agent/shared/lit_search.py {W} q >networks/TN_run/x",
    f"python3 Agent/shared/evidence_prepare.py {W}/{{..,x}}/TN_run",
    f"python3 Agent/shared/evidence_prepare.py {W}/..{{,}}/TN_run",
    f"python3 Agent/shared/evidence_prepare.py {W} --out-dir {W}/{{x,..}}/TN_run",
    f"python3 Agent/shared/lit_search.py {W} q\nsort networks/TN_run/data/holdout.json",
    f"python3 Agent/shared/lit_search.py {W} networks/T?_run",
    f"python3 Agent/shared/lit_search.py {W} ~/x",
    # only the allowed scripts, run as python3 Agent/shared/<script>
    f"sort {W}/data/repair_targets.json",
    f"python3 Agent/shared/merge_names.py map {W}",
    f"python3 -I Agent/shared/lit_search.py {W} q",
    "python3 -c print",
    f"VAR=1 python3 Agent/shared/lit_search.py {W} q",
    f"python3 Agent/shared/lit_search.py {W} cd",
    # a run folder outside networks/ (Ruling AM)
    "python3 Agent/shared/evidence_prepare.py networks_sorghum_tiller/X --only-new",
    "python3 Agent/shared/lit_search.py archive/Y q",
    # Item 4: the allow-list; an unmarked old run, another work folder, anything else
    "python3 Agent/shared/evidence_prepare.py networks_archive/Old_run --only-new",
    "python3 Agent/shared/check_network_structure.py networks/Repair_Oryza__y --dry-run",
    f"python3 Agent/shared/evidence_prepare.py {W}/../Repair_Oryza__y --only-new",
    "python3 Agent/shared/check_network_structure.py tests --dry-run",
    # Agent/ is for reading: an existing file only, never a folder a script writes into, and
    # never the value of a flag a script writes to (prefixes too: argparse reads --ou as --out)
    f"python3 Agent/shared/evidence_compare.py {W} --out Agent/shared/x.json",
    f"python3 Agent/shared/evidence_compare.py {W} --out=Agent/shared/x.json",
    f"python3 Agent/shared/evidence_compare.py {W} --ou Agent/shared/merge_repair.py",
    f"python3 Agent/shared/evidence_prepare.py {W} --out-dir Agent/shared",
    f"python3 Agent/shared/evidence_prepare.py {W} --cache Agent/shared/x",
    f"python3 Agent/shared/evidence_compare.py {W} --batch-dir=Agent",
    "python3 Agent/shared/lit_search.py Agent/shared q",
    # any =value names a path (the ruling); a number is written --n 15
    f"python3 Agent/shared/lit_search.py {W} q --n=15",
])
def test_bash_naming_a_path_outside_the_work_folder_is_refused(project, command):
    assert _refused(_hook(project, "Bash", command=command))


@pytest.mark.parametrize("command", [
    # run_merge.sh prepares and applies; every spelling shlex reads as the subcommand is refused
    f"python3 Agent/shared/merge_repair.py apply {W}",
    f"python3 Agent/shared/merge_repair.py  apply {W}",
    f"python3 Agent/shared/merge_repair.py\tapply {W}",
    f"python3 Agent/shared/merge_repair.py 'apply' {W}",
    f'python3 Agent/shared/merge_repair.py "apply" {W}',
    f"python3 Agent/shared/merge_repair.py ap\\ply {W}",
    f"python3 Agent/shared/merge_repair.py prepare {W}",
    f"python3 Agent/shared/merge_repair.py pre''pare {W}",
    # iteration 0 is the merged baseline prepare made; init would remake it
    f"python3 Agent/shared/snapshot_iteration.py {W} init",
    f"python3 Agent/shared/snapshot_iteration.py {W} 'init'",
])
def test_bash_run_merge_only_subcommands_are_refused(project, command):
    r = _hook(project, "Bash", command=command)
    assert _refused(r), r.stderr
    assert "run_merge.sh" in r.stderr


def test_bash_absolute_source_run_is_refused(project):
    command = f"python3 Agent/shared/evidence_prepare.py {project / 'networks' / 'TN_run'} --only-new"
    assert _refused(_hook(project, "Bash", command=command))


@pytest.mark.parametrize("command", [
    "python3 Agent/shared/merge_repair.py decide {work} 1",
    "python3 Agent/shared/evidence_prepare.py {work} --only-new",
    "python3 Agent/shared/snapshot_iteration.py {work} next --from 0",
    "python3 Agent/shared/lit_search.py {work} \"IPA1 D53 tiller\" --n 15",
    "python3 Agent/shared/check_network_structure.py {work} --iteration 1 --dry-run",
    "python3 Agent/shared/evidence_compare.py {work} --finalise",
    "python3 Agent/shared/evidence_compare.py {work} --out {work}/data/x.json",
    "python3 Agent/shared/evidence_prepare.py {work} --out-dir={work}/batches",
    "python3 Agent/shared/check_network_structure.py {work} --check-quotes Agent/shared/lit_search.py",
])
def test_bash_on_the_work_folder_is_allowed(project, command):
    for work in ("networks/Repair_Oryza__x", str(project / "networks" / "Repair_Oryza__x")):
        r = _hook(project, "Bash", command=command.format(work=work))
        assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("path", [
    "networks_sorghum_tiller/X/data/holdout.json",
    "networks_sorghum_tiller/X/data/reconciled_perturbation_dataset.json",
    "networks_sorghum_tiller/X",
    "archive/Y/data/tests.json",
])
def test_run_folders_outside_networks_are_refused(project, path):
    """Ruling AM: any folder holding data/holdout.json or run_meta.json is a run folder."""
    assert _refused(_hook(project, "Read", file_path=path))
    assert _refused(_hook(project, "Read", file_path=str(project / path)))


def test_the_work_folders_own_holdout_is_allowed(project):
    assert _hook(project, "Read", file_path=f"{W}/data/holdout.json").returncode == 0


def test_unreadable_event_is_refused(project):
    r = subprocess.run([sys.executable, "-I", str(GUARD)], input="not json",
                       capture_output=True, text=True, cwd=project)
    assert r.returncode == 2


def test_repair_settings_run_the_guard_before_every_file_and_shell_tool():
    settings = json.loads(SETTINGS.read_text())
    entries = settings["hooks"]["PreToolUse"]
    tools = {t for e in entries for t in e["matcher"].split("|")}
    assert {"Read", "Write", "Edit", "Bash"} <= tools
    commands = [h["command"] for e in entries for h in e["hooks"]]
    assert "python3 -I Agent/shared/repair_guard.py" in commands
    # the name-sync agent's settings are not the repair agent's
    assert "repair_guard" not in (ROOT / ".claude" / "run_settings.json").read_text()


def test_docs_list_every_refused_character():
    """Item 10: the canonical merge protocol names every refused character."""
    doc = "Agent/MERGE_REPAIR_AGENT.md"
    import re
    import repair_guard
    text = (ROOT / doc).read_text(encoding="utf-8")
    found = re.search(r"\((?:no )?`([^`]*)`, a backtick or a newline\)", text)
    assert found, doc
    listed = set(found.group(1).split())
    assert listed == repair_guard.METACHARACTERS - {"`", "\n", "\r"}, doc
