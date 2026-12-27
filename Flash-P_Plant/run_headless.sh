#!/usr/bin/env bash
# Launch one hands-off /run-flashp in a clean child environment (Plan 4 addendum §2 item 7).
#
#   ./run_headless.sh "<trait in species>" <label> [--mode standard|economy] [--budget USD] [--smoke] [--root DIR]
#                     [--all-model MODEL] [--from-step2 <source NET>]
#
# Standard (default) runs /run-flashp with the tested Trim configuration.
# Economy runs /run-flashp-economy with all agents on Haiku. The legacy trim/cheap flags remain aliases.
# --all-model MODEL (e.g. claude-haiku-5-5) runs every agent on one Claude model: the session, and the
# opus, sonnet and haiku aliases that the agent files, launchers and dispatches name, all resolve to
# MODEL, so the instructions are the same as a normal run. `env -i` would otherwise drop the variables.
# --from-step2 rebuilds from Step 2: `run_folder.py --from` makes a new run folder holding the source
# run's Step 1–1.6 data (held-back fifth included, REFINEMENT's added edges left out), and the run
# starts at Step 2 in it (Agent/ORCHESTRATOR.md → *Rebuild from Step 2*).
#
# Run from Flash-P_Plant (or pass --root). Writes runs/<label>/: run_transcript.jsonl
# (stream-json), run_stderr.log, networks_before.txt / networks_after.txt and run_meta.json
# (networks_created: this run's folder; networks_appeared: every folder new during the run).
# `env -i`: the child must not inherit this shell's Claude Code session (CLAUDECODE,
# CLAUDE_CODE_*), which would make it attach to or refuse to start inside the parent.
# --strict-mcp-config: a run loads no MCP servers or connectors (the pipeline uses none; a claude.ai
# connector's instructions were attached to tool results in bench_r1_ath_flowering_time).
# Auto-memory is off (here and in run_settings.json): it is keyed by the git root, so a run
# would otherwise read and write the developer's memory folder and later runs would inherit
# notes from earlier ones.
# Permissions come from .claude/run_settings.json merged with the project and user settings
# layers (dontAsk: anything not allowed is denied and logged); the launcher refuses to run
# when a .claude/settings.local.json exists, since that layer is git-ignored and would merge
# into the run's permissions invisibly. Exit status: child failure, 1 on incomplete output, 2 on bad arguments.
set -euo pipefail

usage() {
  echo "usage: $0 \"<trait in species>\" <label> [--mode standard|economy] [--budget USD] [--smoke] [--root DIR] [--all-model MODEL] [--from-step2 NET]" >&2
  exit 2
}
[[ $# -ge 2 ]] || usage
TRAIT=$1
LABEL=$2
shift 2
BUDGET=""
MODE=""
SMOKE=0
ALL_MODEL=""
FROM=""
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
while [[ $# -gt 0 ]]; do
  case $1 in
    --budget) [[ $# -ge 2 ]] || usage; BUDGET=$2; shift 2 ;;
    --mode) [[ $# -ge 2 && -z $MODE ]] || usage; MODE=$2; shift 2 ;;
    --smoke) SMOKE=1; shift ;;
    --root) [[ $# -ge 2 ]] || usage; ROOT="$(cd "$2" && pwd)"; shift 2 ;;
    --all-model) [[ $# -ge 2 && $2 =~ ^claude-[a-z0-9.-]+$ ]] || usage; ALL_MODEL=$2; shift 2 ;;
    --from-step2) [[ $# -ge 2 && -z $FROM ]] || usage; FROM=$2; shift 2 ;;
    *) usage ;;
  esac
done
case ${MODE:-standard} in
  standard|trim) MODE=trim ;;
  economy|cheap) MODE=cheap ;;
  *) echo "--mode must be standard or economy" >&2; exit 2 ;;
esac
[[ -z $BUDGET || $BUDGET =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "--budget must be a positive number" >&2; exit 2; }
[[ $LABEL =~ ^[A-Za-z0-9_.-]+$ && $LABEL != .* ]] || { echo "label must match [A-Za-z0-9_.-]+" >&2; exit 2; }
if [[ -e $ROOT/.claude/settings.local.json ]]; then
  echo "$ROOT/.claude/settings.local.json exists; refusing (it is git-ignored and would merge into the run's permissions invisibly)" >&2
  exit 2
fi

# Preserve the ordinary user-session values used by CLI subscription authentication.
# Session/credential override variables are still deliberately excluded.
LOCAL_SESSION_ENV=()
for name in USER LOGNAME SHELL TMPDIR __CF_USER_TEXT_ENCODING; do
  if value=$(printenv "$name"); then LOCAL_SESSION_ENV+=("$name=$value"); fi
done
# Check the same clean environment that launches research. Do not fall back to API billing.
if ! env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" TERM=dumb \
    ${LOCAL_SESSION_ENV[@]+"${LOCAL_SESSION_ENV[@]}"} claude auth status 2>/dev/null \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("loggedIn") and d.get("authMethod")=="claude.ai" and d.get("apiProvider")=="firstParty" else 1)' 2>/dev/null; then
  echo "Sign in to Claude Code with your Claude subscription (claude auth login). This launcher requires subscription authentication." >&2
  exit 2
fi

cd "$ROOT"
NET=""
RUN_DIR="runs/$LABEL"
if [[ -e $RUN_DIR ]]; then
  echo "$RUN_DIR exists; choose a new label" >&2
  exit 2
fi
mkdir -p runs networks
mkdir "$RUN_DIR"

if [[ $SMOKE -eq 1 ]]; then
  PROMPT="Run this command and reply with its first output line only: python3 Agent/shared/best_model.py tests/fixtures/Stay_Green_In_Sorghum"
else
  case $MODE in
    trim) PROMPT="/run-flashp $TRAIT" ;;
    cheap) PROMPT="/run-flashp-economy $TRAIT" ;;
  esac
fi
ARGS=(-p "$PROMPT" --settings .claude/run_settings.json --permission-mode dontAsk --strict-mcp-config
      --output-format stream-json --verbose)
if [[ -n $BUDGET ]]; then
  ARGS+=(--max-budget-usd "$BUDGET")
fi
MODEL_ENV=()
if [[ -n $ALL_MODEL ]]; then
  ARGS+=(--model "$ALL_MODEL")
  MODEL_ENV=(ANTHROPIC_DEFAULT_OPUS_MODEL="$ALL_MODEL" ANTHROPIC_DEFAULT_SONNET_MODEL="$ALL_MODEL"
             ANTHROPIC_DEFAULT_HAIKU_MODEL="$ALL_MODEL" CLAUDE_CODE_SUBAGENT_MODEL="$ALL_MODEL")
fi

ls -1 networks > "$RUN_DIR/networks_before.txt"
if [[ -n $FROM && $SMOKE -eq 0 ]]; then
  [[ -f $FROM/data/evidence.json ]] || { echo "--from-step2: $FROM has no data/evidence.json" >&2; exit 2; }
  NET=$(python3 Agent/shared/run_folder.py --from "$FROM" --mode "$MODE" | sed -n 's/^Run folder: //p')
  [[ -n $NET ]] || { echo "--from-step2: run_folder.py made no run folder" >&2; exit 2; }
  PROMPT="$PROMPT (rebuild from Step 2 in Run folder: $NET)"
  ARGS[1]=$PROMPT   # ARGS=(-p "$PROMPT" …) was built above
fi
COMMIT=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)
DIRTY=$( (git -C "$ROOT" status --porcelain -- . 2>/dev/null || true) | wc -l | tr -d ' ')
STARTED=$(date -Iseconds)

set +e
env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" TERM=dumb CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 \
  ${LOCAL_SESSION_ENV[@]+"${LOCAL_SESSION_ENV[@]}"} \
  ${MODEL_ENV[@]+"${MODEL_ENV[@]}"} claude "${ARGS[@]}" < /dev/null > "$RUN_DIR/run_transcript.jsonl" 2> "$RUN_DIR/run_stderr.log"
STATUS=$?
set -e

FINISHED=$(date -Iseconds)
ls -1 networks > "$RUN_DIR/networks_after.txt"

python3 - "$RUN_DIR" "$LABEL" "$TRAIT" "$COMMIT" "$DIRTY" "$STARTED" "$FINISHED" \
         "$STATUS" "$BUDGET" "$SMOKE" "$MODE" "$ALL_MODEL" "$FROM" "$NET" <<'PY'
import json
import re
import sys
from pathlib import Path
from run_completion import record_provider, verified_network

run, label, trait, commit, dirty, started, finished, status, budget, smoke, mode, all_model, from_step2, rebuild = sys.argv[1:]
run = Path(run)
result, compactions, session = {}, 0, ""
for line in (run / "run_transcript.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if not isinstance(ev, dict):
        continue
    if ev.get("type") == "system" and ev.get("subtype") == "compact_boundary":
        compactions += 1
    if ev.get("type") == "system" and ev.get("subtype") == "init":
        session = ev.get("session_id", "") or session
    if ev.get("type") == "result":
        result = ev
before = set((run / "networks_before.txt").read_text().splitlines())
after = (run / "networks_after.txt").read_text().splitlines()
appeared = sorted(n for n in after if n not in before and (Path("networks") / n).is_dir())
transcript = (run / "run_transcript.jsonl").read_text(encoding="utf-8", errors="replace")
if rebuild:
    owned = [Path(rebuild).name] if Path(rebuild).name in appeared else []
else:
    owned = [name for name in appeared if f"networks/{name}/" in transcript
             or re.search(rf"Run folder: networks/{re.escape(name)}(?![\w.-])", transcript)]
created = []
meta = {
    "provider": "claude", "label": label, "trait": trait, "mode": mode, "configuration": {"trim": "standard", "cheap": "economy"}.get(mode, mode),
    "smoke": smoke == "1", "commit": commit,
    "all_model": all_model or None,
    "rebuilt_from": from_step2 or None,
    "dirty_files": int(dirty or 0), "started": started, "finished": finished,
    "exit_status": int(status),
    "is_error": bool(result.get("is_error", True)) if result else True,
    "result_subtype": result.get("subtype", ""),
    "total_cost_usd": result.get("total_cost_usd"),
    "model_usage": result.get("modelUsage", {}),
    "num_turns": result.get("num_turns"),
    "duration_ms": result.get("duration_ms"),
    "permission_denials": result.get("permission_denials", []) or [],
    "compactions": compactions,
    "session_id": session or result.get("session_id", ""),
    "budget_usd": float(budget) if budget else None,
    "networks_created": created,
    "networks_appeared": appeared,
    "final_reply": result.get("result", ""),
}
if int(status) == 0 and not meta["smoke"]:
    try:
        if meta["is_error"] or result.get("subtype") != "success":
            raise ValueError("Claude did not report successful completion.")
        if len(owned) != 1:
            raise ValueError("Could not identify a unique run folder in the Claude transcript.")
        net = Path("networks") / owned[0]
        if not verified_network(net, mode):
            raise ValueError(f"Incomplete scientific output in {net}. Check validation, refinement, export and Studio.")
        record_provider(net, meta)
        created.append(net.name)
    except (ValueError, OSError) as error:
        status = 1
        meta.update(exit_status=1, is_error=True, archive_error=str(error))
        print(error, file=sys.stderr)
(run / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print(f"{label}: exit {status}, cost {meta['total_cost_usd']}, turns {meta['num_turns']}, "
      f"networks_created {meta['networks_created']}")
sys.exit(int(status))
PY
