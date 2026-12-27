#!/usr/bin/env python3
"""
Merge repair: PreToolUse hook that keeps the repair agent inside its work folder.

Wired in .claude/repair_settings.json (the repair agent's settings only):
    "hooks": {"PreToolUse": [{"matcher": "Read|Write|Edit|Bash|Glob|Grep|NotebookEdit",
      "hooks": [{"type": "command", "command": "python3 -I Agent/shared/repair_guard.py"}]}]}

Claude Code's Read tool reads anything under the working directory without an allow rule, and
the allowed scripts take any path, so the permission rules alone cannot keep the agent out of
the source runs and the merged folder, which hold the held-back tests. This hook lets a call
through (exit 0) only when everything it names is on an allow-list, and otherwise refuses it
(exit 2, the reason on stderr, which Claude Code shows the agent).

The work folder is the one run_merge.sh names in the environment variable FLASHP_REPAIR_WORK
(an absolute networks/Repair_* path holding data/repair_marker.json); the agent cannot set it.
Unset, nothing in any work folder is allowed; set to anything else, every call is refused.
The other allowed places are the project's (the folder holding this script's Agent/):

- Read (and Glob, Grep): a path under the work folder, Agent/, .claude/agents/ or CLAUDE.md.
  Glob and Grep name a path (no path means the whole project, refused), and a Glob pattern
  may not be absolute or climb with ``..``.
- Write, Edit, NotebookEdit: a path under the work folder only.
- Bash: exactly ``python3 Agent/shared/<script> <args>``, <script> one of the scripts the
  settings' Bash allow rules name, with no shell metacharacter or expansion anywhere
  (``; & | < > ( ) { } $ ` * ? [ ] ~`` and newlines), no ``cd``, and not a subcommand only
  run_merge.sh runs (merge_repair.py prepare or apply, snapshot_iteration.py init). Every
  path-valued argument must lie under the work folder, or be an existing file under Agent/
  (read-only use: never a folder a script writes into). Path-valued are: a word holding ``/``
  (and no whitespace), ``.``/``..`` or naming something that exists; the value of any
  ``--flag=value``; and the value of a flag a script writes to (``--out``, ``--out-dir``,
  ``--cache``, ``--batch-dir`` or a prefix argparse would read as one), which must lie under
  the work folder.

A path is resolved with os.path.realpath against the event's ``cwd``, so ``..`` and symlinks
cannot leave an allowed place. Second line of defence: a path inside a run folder (an
ancestor directory holding ``data/holdout.json`` or ``run_meta.json``) other than the work
folder is refused even where the allow-list would let it through. Fails closed: an event or a
settings file it cannot read refuses the call.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Optional, Set

ENV_WORK = "FLASHP_REPAIR_WORK"
WORK_PREFIX = "Repair_"
WORK_MARKER = os.path.join("data", "repair_marker.json")
RUN_MARKERS = (os.path.join("data", "holdout.json"), "run_meta.json")
METACHARACTERS = set(";&|<>(){}$`*?[]~\n\r")
# The project the hook runs in: run as "python3 -I Agent/shared/repair_guard.py" from it.
# Not resolved, so a project whose Agent/ is a link still names its own folders.
PROJECT = Path(os.path.abspath(__file__)).parents[2]
READ_ROOTS = ("Agent", os.path.join(".claude", "agents"), "CLAUDE.md")
SETTINGS = Path(__file__).resolve().parents[2] / ".claude" / "repair_settings.json"
SCRIPT_RULE = re.compile(r"^Bash\(python3 (Agent/shared/[\w-]+\.py) \*\)$")
# Subcommands of allowed scripts that only run_merge.sh runs: prepare and apply build the work
# folder and replay onto the merged folder; init would remake iteration 0, the merged baseline.
RUN_MERGE_ONLY = {"Agent/shared/merge_repair.py": {"prepare", "apply"},
                  "Agent/shared/snapshot_iteration.py": {"init"}}
# Flags of the allowed scripts whose value a script writes to (evidence_prepare --out-dir,
# --cache; evidence_compare --out, --batch-dir, --cache)
WRITE_FLAGS = ("--out", "--out-dir", "--cache", "--batch-dir")
PATH_KEYS = ("file_path", "path", "notebook_path")
READ_TOOLS = ("Read", "Glob", "Grep")
WRITE_TOOLS = ("Write", "Edit", "NotebookEdit")


class Refused(Exception):
    """The call is refused; the message says why."""


def allowed_scripts(settings: Path = SETTINGS) -> Set[str]:
    """The scripts the repair settings' Bash allow rules name (Agent/shared/<script>.py)."""
    rules = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["allow"]
    return {m.group(1) for m in map(SCRIPT_RULE.match, rules) if m}


def _under(full: str, root: str) -> bool:
    return full == root or full.startswith(root.rstrip(os.sep) + os.sep)


def _in_run_folder(full: str, work: Optional[str]) -> bool:
    """True when ``full`` or an ancestor holds a run marker, the work folder excepted."""
    here = full
    while True:
        if work is not None and here == work:
            return False
        if any(os.path.isfile(os.path.join(here, m)) for m in RUN_MARKERS):
            return True
        parent = os.path.dirname(here)
        if parent == here:
            return False
        here = parent


def work_folder() -> Optional[str]:
    """The work folder FLASHP_REPAIR_WORK names (resolved), or None when it is unset."""
    value = os.environ.get(ENV_WORK)
    if not value:
        return None
    full = os.path.realpath(value)
    if not (os.path.isabs(value) and os.path.basename(full).startswith(WORK_PREFIX)
            and os.path.isfile(os.path.join(full, WORK_MARKER))):
        raise Refused(f"{ENV_WORK}={value} is not a repair work folder (an absolute "
                      f"networks/{WORK_PREFIX}* path holding {WORK_MARKER}); run_merge.sh sets it")
    return full


class _Places:
    """Where the call may reach: the work folder (read and write) and the read roots."""

    def __init__(self, cwd: str):
        self.cwd = cwd
        self.work = work_folder()
        self.read_roots = [os.path.realpath(PROJECT / r) for r in READ_ROOTS]
        self.agent_root = self.read_roots[0]

    def resolve(self, path: str) -> str:
        return os.path.realpath(os.path.join(self.cwd, os.path.expanduser(path)))

    def in_work(self, full: str) -> bool:
        return self.work is not None and _under(full, self.work)

    def in_read_roots(self, full: str) -> bool:
        return (any(_under(full, r) for r in self.read_roots)
                and not _in_run_folder(full, self.work))

    def refusal(self, path: str, write: bool, where: Optional[str] = None) -> str:
        where = where or ("the work folder" if write
                          else "the work folder, Agent/, .claude/agents/ or CLAUDE.md")
        unset = (f" ({ENV_WORK} is not set, so no work folder is open)"
                 if self.work is None else f" (the work folder is {self.work})")
        return (f"{path} is outside {where}{unset}: the merged folder, the source runs and "
                f"every other run hold held-back tests and are never read or written during "
                f"repair")


def _check_path(places: _Places, path: str, write: bool) -> None:
    full = places.resolve(path)
    if places.in_work(full) or (not write and places.in_read_roots(full)):
        return
    raise Refused(places.refusal(path, write))


def _write_flag(flag: str) -> bool:
    """A flag whose value a script writes to, or a prefix argparse would expand to one."""
    return len(flag) > 2 and any(f.startswith(flag) for f in WRITE_FLAGS)


def _path_like(word: str, cwd: str) -> bool:
    return (("/" in word and not any(c.isspace() for c in word)) or word in (".", "..")
            or os.path.lexists(os.path.join(cwd, word)))


def _check_bash_value(places: _Places, value: str, write: bool, flag: str = "") -> None:
    """A path-valued Bash argument: under the work folder; or, read-only, an existing file
    under Agent/ (a folder there could be where the script writes its output)."""
    full = places.resolve(value)
    if places.in_work(full):
        return
    if write:
        raise Refused(f"{flag} {value}: the script writes there, and only the work folder "
                      f"may be written" + ("" if places.work else f" ({ENV_WORK} is not set)"))
    if (os.path.isfile(full) and _under(full, places.agent_root)
            and not _in_run_folder(full, places.work)):
        return
    hint = (f"; a value that is not a path is written {flag} <value>, not {flag}=<value>"
            if flag else "")
    raise Refused(places.refusal(value, write=False, where="the work folder (or an existing "
                                                           "file under Agent/)") + hint)


def _bash_refusal(command: str, places: _Places) -> Optional[str]:
    bad = sorted(METACHARACTERS & set(command))
    if bad:
        shown = ", ".join("newline" if c in "\n\r" else c for c in bad)
        return (f"commands may not contain shell metacharacters or expansions ({shown}); run "
                f"one python3 Agent/shared/<script> command with plain arguments")
    try:
        words = shlex.split(command, posix=True)
    except ValueError as exc:
        return f"cannot read the command ({exc})"
    scripts = allowed_scripts()
    if len(words) < 2 or words[0] != "python3" or words[1] not in scripts:
        return (f"only python3 Agent/shared/<script> commands may run, <script> one of "
                f"{', '.join(sorted(Path(s).name for s in scripts))}")
    if "cd" in words:
        return "cd is not allowed"
    # Checked on the parsed words, so no spelling (extra spaces, a tab, quotes, a backslash)
    # slips past; any position, since argparse reads a positional wherever it stands.
    reserved = sorted(RUN_MERGE_ONLY.get(words[1], set()) & set(words[2:]))
    if reserved:
        return (f"{Path(words[1]).name} {reserved[0]} is run by run_merge.sh, never by the "
                f"repair agent")
    pending = None                  # a write flag whose value is the next word
    try:
        for word in words[2:]:
            if pending is not None:
                _check_bash_value(places, word, write=True, flag=pending)
                pending = None
            elif word.startswith("--"):
                flag, eq, value = word.partition("=")
                if eq:              # any =value names a path (Item 4 ruling)
                    _check_bash_value(places, value, write=_write_flag(flag), flag=flag)
                elif _write_flag(flag):
                    pending = flag
            elif _path_like(word, places.cwd):
                _check_bash_value(places, word, write=False)
    except Refused as exc:
        return str(exc)
    return None


def _tool_refusal(tool: str, tool_input: dict, places: _Places) -> Optional[str]:
    write = tool in WRITE_TOOLS
    paths = [str(tool_input[k]) for k in PATH_KEYS if tool_input.get(k)]
    if tool in ("Glob", "Grep"):
        if not paths:
            return (f"{tool} needs a path under the work folder or Agent/ (without one it "
                    f"searches the whole project)")
        pattern = str(tool_input.get("pattern") or "")
        if tool == "Glob" and (os.path.isabs(pattern) or ".." in Path(pattern).parts
                               or pattern.startswith("~")):
            return f"Glob pattern {pattern} may not be absolute or climb with .."
    elif not paths:
        return f"{tool} names no path"
    try:
        for path in paths:
            _check_path(places, path, write)
    except Refused as exc:
        return str(exc)
    return None


def refusal(event: dict) -> Optional[str]:
    """Why the call is refused, or None to let it through."""
    tool = event.get("tool_name") or ""
    tool_input = event.get("tool_input") or {}
    try:
        places = _Places(event.get("cwd") or os.getcwd())
    except Refused as exc:
        return str(exc)
    if tool == "Bash":
        return _bash_refusal(str(tool_input.get("command") or ""), places)
    if tool in READ_TOOLS or tool in WRITE_TOOLS:
        return _tool_refusal(tool, tool_input, places)
    return None                     # WebSearch and the like name no path


def main() -> int:
    try:
        event = json.load(sys.stdin)
        why = refusal(event) if isinstance(event, dict) else "the hook event is not an object"
    except Exception as exc:                      # fail closed: never let an unread call pass
        why = f"repair guard could not check the call ({exc})"
    if why:
        print(f"merge repair: refused: {why}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
