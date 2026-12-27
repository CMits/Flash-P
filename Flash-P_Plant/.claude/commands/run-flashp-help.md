---
description: List the FLASH-P slash commands available in this folder and what each one does.
argument-hint: (no arguments)
model: claude-haiku-4-5
---

# FLASH-P commands

Show the user a concise reference of the FLASH-P slash commands available **in this folder**.
Do NOT run any pipeline — this command only prints help.

## How to build the list
1. List the command files in `.claude/commands/` (every `*.md` except this one,
   `run-flashp-help.md`).
2. For each, read **only the YAML frontmatter** (the lines between the `---` fences) to get its
   `description` and `argument-hint`. Do not read the rest of the file.
3. Derive each command name from its filename (e.g. `run-flashp-studio.md` → `/run-flashp-studio`).

## What to print
A short intro line, then a markdown table with one row per command:

| Command | What it does | Usage |
|---|---|---|
| `/<name>` | (its `description`, trimmed to one line) | `/<name> <argument-hint>` |

Order the rows: `/run-flashp` (Standard), then `/run-flashp-economy` (Economy),
then `/run-flashp-studio` and `/run-flashp-help`. List other primary commands only if they exist here. Only include commands that actually exist here.
Mention `/run-flashp-trim` and `/run-flashp-cheap` in one compatibility note below the table when present.

Standard uses Sonnet at medium effort, with candidate assessment, linking and upstream workers on Sonnet,
with the existing Trim agent configuration to aim for a Claude Pro 5-hour window. Economy runs every task
on Haiku at medium effort; its scientific coverage and fit may differ. `start_cheap.sh` remains available
for sessions that pin every Claude model alias to Haiku. Both commands use the same scientific workflow.
If the user has set the `CLAUDE_CODE_EFFORT_LEVEL` environment variable, it overrides the effort of
every mode.

Close with one line: *each run writes to its own folder, `networks/<Trait>_<Sp>__<mode>_<YYYYMMDD-HHMM>/`, and this list
reflects exactly the commands available in this folder.*

Keep the whole response compact — a glanceable overview, no extra commentary.
