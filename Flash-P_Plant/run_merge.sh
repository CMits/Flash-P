#!/usr/bin/env bash
# Merge finished single-trait networks of one species into one multi-trait run folder.
#
#   ./run_merge.sh <label> <NET> <NET> [<NET> ...] [--budget USD] [--skip-agent] [--root DIR]
#                  [--no-repair] [--repair-budget USD]
#
# Makes <root>/Merged_<Genus>__<label>/ (Genus from the first network's metadata.species) and
# runs, stopping at the first step that fails:
#   1. merge_names.py candidates   node pairs that may be one entity under two names
#   2. the name-sync agent         (claude -p, Sonnet) writes data/name_decisions.json;
#                                  transcript in name_sync_transcript.jsonl
#   3. merge_names.py map          checks the decisions against the merge's hard rules
#   4. merge_networks.py           writes the merged run folder
#   5. merge_score.py              per-trait fit of the merged network against each source
#   6. the repair (unless --no-repair):
#      merge_repair.py prepare     the work folder Repair_<Genus>__<label> beside the merged
#                                  folder, holding no held-back test, and its targets (the
#                                  merge-broken shown tests); none -> the repair is skipped
#                                  and data/repair_log.json says so
#      merge_diagnose.py           added-input ablation and redundant shortcuts
#      the repair agent            (claude -p, Sonnet, .claude/repair_settings.json, at most
#                                  --repair-budget USD, default 5) keeps or reverts up to 2
#                                  iterations of fixes; transcript in <work>/repair_transcript.jsonl
#      merge_repair.py apply       re-checks the kept fixes and replays them onto the merged
#                                  folder as refinement/iteration_1 (data/repair_log.json,
#                                  with the agent's exit status); a refusal is logged there
#      merge_score.py              again: single, merged and repaired fit, and what the repair
#                                  did (merge_summary.json "repair"); after a refused apply
#                                  the run then exits with apply's status
# --skip-agent reuses an existing data/name_decisions.json (reruns, tests); without it, a
# merged folder that already holds decisions is refused rather than overwritten. For the
# repair it reuses an existing work folder's iterations (no agent) and applies them; with no
# work folder the repair is skipped. A merged folder that was already repaired (refinement/)
# is refused before anything is rewritten.
# --root defaults to networks/ beside this script; the permission rules that let the agents
# write (Write(networks/**), Write(networks/Repair_*/**)) match only a folder under networks/,
# so with any other --root the repair is skipped (the merge still runs).
# Run the networks' paths from anywhere; they are made absolute. Exit status: the failing
# step's; 2 on bad arguments. A repair agent that exits non-zero (budget spent, an error) does
# not stop the run: apply re-checks whatever iterations it decided.
set -euo pipefail

usage() {
  echo "usage: $0 <label> <NET> <NET> [<NET> ...] [--budget USD] [--skip-agent] [--root DIR] [--no-repair] [--repair-budget USD]" >&2
  exit 2
}
[[ $# -ge 3 ]] || usage
LABEL=$1
shift
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$HERE/networks"
BUDGET=5
REPAIR_BUDGET=5
SKIP=0
REPAIR=1
NETS=()
while [[ $# -gt 0 ]]; do
  case $1 in
    --budget) [[ $# -ge 2 ]] || usage; BUDGET=$2; shift 2 ;;
    --skip-agent) SKIP=1; shift ;;
    --no-repair) REPAIR=0; shift ;;
    --repair-budget) [[ $# -ge 2 ]] || usage; REPAIR_BUDGET=$2; shift 2 ;;
    --root) [[ $# -ge 2 ]] || usage; mkdir -p "$2"; ROOT="$(cd "$2" && pwd)"; shift 2 ;;
    -*) usage ;;
    *) NETS+=("$1"); shift ;;
  esac
done
[[ ${#NETS[@]} -ge 2 ]] || usage
[[ $LABEL =~ ^[A-Za-z0-9_.-]+$ && $LABEL != .* ]] || { echo "label must match [A-Za-z0-9_.-]+" >&2; exit 2; }
[[ $BUDGET =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "--budget must be a positive number" >&2; exit 2; }
[[ $REPAIR_BUDGET =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "--repair-budget must be a positive number" >&2; exit 2; }
ABS=()
for n in "${NETS[@]}"; do
  [[ -f $n/network/network.json ]] || { echo "$n has no network/network.json" >&2; exit 2; }
  ABS+=("$(cd "$n" && pwd)")
done

GENUS=$(python3 -I - "${ABS[0]}/network/network.json" <<'PY'
import json, sys
species = json.load(open(sys.argv[1], encoding="utf-8")).get("metadata", {}).get("species", "")
print((species.split() or ["Unknown"])[0])
PY
)
# Keep the ordinary login environment while dropping inherited CLI sessions.
LOCAL_SESSION_ENV=()
for name in USER LOGNAME SHELL TMPDIR __CF_USER_TEXT_ENCODING; do
  if value=$(printenv "$name"); then LOCAL_SESSION_ENV+=("$name=$value"); fi
done

if [[ $SKIP -eq 0 ]]; then
  if ! env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" TERM=dumb \
      ${LOCAL_SESSION_ENV[@]+"${LOCAL_SESSION_ENV[@]}"} claude auth status 2>/dev/null \
      | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("loggedIn") and d.get("authMethod")=="claude.ai" and d.get("apiProvider")=="firstParty" else 1)' 2>/dev/null; then
    echo "Sign in to Claude Code with your Claude subscription (claude auth login). This launcher requires subscription authentication." >&2
    exit 2
  fi
fi

MERGED="$ROOT/Merged_${GENUS}__${LABEL}"
WORK="$ROOT/Repair_${GENUS}__${LABEL}"         # merge_repair.work_path(MERGED)
DECISIONS="$MERGED/data/name_decisions.json"
# a repair was replayed onto this merged baseline: re-merging would leave refinement/ stale
if [[ -e $MERGED/refinement ]]; then
  echo "$MERGED/refinement exists: this merged folder was already repaired; choose a new label" >&2
  exit 2
fi
if [[ $SKIP -eq 0 && -e $DECISIONS ]]; then
  echo "$DECISIONS exists; use --skip-agent to reuse it or choose a new label" >&2
  exit 2
fi
if [[ $SKIP -eq 1 && ! -f $DECISIONS ]]; then
  echo "--skip-agent: $DECISIONS does not exist" >&2
  exit 2
fi
if [[ $SKIP -eq 0 && $REPAIR -eq 1 && -e $WORK ]]; then
  echo "$WORK exists; use --skip-agent to apply its iterations, --no-repair, or a new label" >&2
  exit 2
fi

cd "$HERE"
mkdir -p "$MERGED/data"
# a repair log describes this run's repair (merge_score reports it as the summary's "repair"):
# a rerun's stale log would report a repair this run did not make
rm -f "$MERGED/data/repair_log.json"
# the single networks' sweeps, kept between this run's merge_score calls (never across runs)
SINGLE_CACHE="$MERGED/validation/merge_single_cache.json"
rm -f "$SINGLE_CACHE"
python3 Agent/shared/merge_names.py candidates --out "$MERGED" "${ABS[@]}"

if [[ $SKIP -eq 0 ]]; then
  PROMPT="Follow Agent/NAME_SYNC_AGENT.md. The merged folder is $MERGED"
  set +e
  env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" TERM=dumb CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 \
    ${LOCAL_SESSION_ENV[@]+"${LOCAL_SESSION_ENV[@]}"} \
    claude -p "$PROMPT" --agent flashp-name-sync --tools Read,Write --model sonnet --settings .claude/run_settings.json --permission-mode dontAsk \
      --strict-mcp-config --max-budget-usd "$BUDGET" --output-format stream-json --verbose \
      < /dev/null > "$MERGED/name_sync_transcript.jsonl" 2> "$MERGED/name_sync_stderr.log"
  STATUS=$?
  set -e
  [[ $STATUS -eq 0 ]] || { echo "name-sync agent failed (exit $STATUS); see $MERGED/name_sync_transcript.jsonl" >&2; exit "$STATUS"; }
  [[ -f $DECISIONS ]] || { echo "the name-sync agent wrote no $DECISIONS" >&2; exit 1; }
fi

python3 Agent/shared/merge_names.py map "$MERGED"
python3 Agent/shared/merge_networks.py "$MERGED" "${ABS[@]}"
python3 Agent/shared/merge_score.py "$MERGED" --single-cache "$SINGLE_CACHE"
echo "merged network: $MERGED"

[[ $REPAIR -eq 1 ]] || { echo "repair: skipped (--no-repair)"; exit 0; }
# the repair agent's permissions and its guard (repair_guard.py) cover only networks/ here
if [[ ! -d $HERE/networks || "$(cd "$ROOT" && pwd -P)" != "$(cd "$HERE/networks" && pwd -P)" ]]; then
  echo "repair: skipped (--root $ROOT is not $HERE/networks, the only folder the repair agent may work in)"
  exit 0
fi
if [[ $SKIP -eq 1 && ! -d $WORK ]]; then
  echo "repair: skipped (--skip-agent and no work folder $WORK)"
  exit 0
fi
[[ -d $WORK ]] || python3 Agent/shared/merge_repair.py prepare "$MERGED"
TARGETS=$(python3 -I - "$WORK/data/repair_targets.json" <<'PY'
import json, sys
print(len(json.load(open(sys.argv[1], encoding="utf-8")).get("targets") or []))
PY
)
if [[ $TARGETS -eq 0 ]]; then
  # the log tells "nothing to repair" apart from --no-repair (no log)
  python3 -I - "$MERGED/data/repair_log.json" <<'PY'
import json, sys
# the note is merge_score.NO_TARGETS_NOTE
open(sys.argv[1], "w", encoding="utf-8").write(json.dumps({"note": "no merge-broken shown tests"}, indent=1) + "\n")
PY
  # scored again so merge_summary.json's "repair" says no_targets (repaired = merged)
  python3 Agent/shared/merge_score.py "$MERGED" --single-cache "$SINGLE_CACHE"
  echo "repair: no merge-broken shown tests; nothing to repair"
  exit 0
fi

if [[ $SKIP -eq 0 ]]; then
  python3 Agent/shared/merge_diagnose.py "$WORK"
  PROMPT="Follow Agent/MERGE_REPAIR_AGENT.md. The work folder is $WORK"
  set +e
  # FLASHP_REPAIR_WORK names the one folder the guard hook (repair_guard.py) lets the agent
  # write and read beyond Agent/; the agent cannot set it
  env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" TERM=dumb CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 \
    ${LOCAL_SESSION_ENV[@]+"${LOCAL_SESSION_ENV[@]}"} \
    FLASHP_REPAIR_WORK="$WORK" \
    claude -p "$PROMPT" --agent flashp-merge-repair --tools Read,Write,Edit,Bash,WebSearch --model sonnet \
      --settings .claude/repair_settings.json --permission-mode dontAsk --strict-mcp-config \
      --max-budget-usd "$REPAIR_BUDGET" --output-format stream-json --verbose \
      < /dev/null > "$WORK/repair_transcript.jsonl" 2> "$WORK/repair_stderr.log"
  STATUS=$?
  set -e
  # iterations decided before the agent stopped (budget spent, an error) are still checked
  # and applied: apply trusts none of the agent's records
  [[ $STATUS -eq 0 ]] || echo "repair agent exited $STATUS; see $WORK/repair_transcript.jsonl; applying what it kept" >&2
  AGENT_EXIT=(--agent-exit "$STATUS")
else
  AGENT_EXIT=()                                  # --skip-agent: no agent ran this time
fi

# a refused apply writes data/repair_log.json {"refused", "agent_exit"}; the run is still
# scored (repaired = merged) so the summary says so, then fails
set +e
python3 Agent/shared/merge_repair.py apply "$WORK" "$MERGED" "${AGENT_EXIT[@]}"
APPLY=$?
set -e
python3 Agent/shared/merge_score.py "$MERGED" --single-cache "$SINGLE_CACHE"
if [[ $APPLY -ne 0 ]]; then
  echo "repair: apply refused (exit $APPLY); repaired = merged; see $MERGED/data/repair_log.json" >&2
  exit "$APPLY"
fi
echo "repaired network: $MERGED (work folder $WORK)"
