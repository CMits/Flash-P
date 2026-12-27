#!/usr/bin/env bash
# Open an interactive Claude Code session for a cheap FLASH-P build, with every agent on Haiku.
#
#   ./start_cheap.sh ["<trait in species>"] [--model MODEL]
#
# With a trait the session starts `/run-flashp-economy <trait>` at once; without one, type it.
# /run-flashp-economy already dispatches every subagent on Haiku. This launcher also points the opus,
# sonnet and haiku aliases and the subagent default at MODEL (default claude-haiku-5-5), the same
# variables as run_headless.sh --all-model, so a dispatch that leaves out `model: haiku` still runs
# on it. The session starts in this folder, where the commands and agent files live.
# Exit status: claude's; 2 on bad arguments.
set -euo pipefail

usage() {
  echo "usage: $0 [\"<trait in species>\"] [--model MODEL]" >&2
  exit 2
}
MODEL=claude-haiku-5-5
TRAIT=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --model) [[ $# -ge 2 && $2 =~ ^claude-[a-z0-9.-]+$ ]] || usage; MODEL=$2; shift 2 ;;
    -*) usage ;;
    *) [[ -z $TRAIT ]] || usage; TRAIT=$1; shift ;;
  esac
done

cd "$(dirname "${BASH_SOURCE[0]}")"
# A standalone Economy session uses Claude subscription authentication and no API overrides.
LOCAL_SESSION_ENV=()
for name in USER LOGNAME SHELL TMPDIR __CF_USER_TEXT_ENCODING; do
  if value=$(printenv "$name"); then LOCAL_SESSION_ENV+=("$name=$value"); fi
done
COMMON_ENV=(HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" TERM="${TERM:-dumb}" CLAUDE_CODE_DISABLE_AUTO_MEMORY=1)
if ! env -i "${COMMON_ENV[@]}" ${LOCAL_SESSION_ENV[@]+"${LOCAL_SESSION_ENV[@]}"} claude auth status 2>/dev/null \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("loggedIn") and d.get("authMethod")=="claude.ai" and d.get("apiProvider")=="firstParty" else 1)' 2>/dev/null; then
  echo "Sign in to Claude Code with your Claude subscription (claude auth login). Economy requires subscription authentication." >&2
  exit 2
fi
MODEL_ENV=(ANTHROPIC_DEFAULT_OPUS_MODEL="$MODEL" ANTHROPIC_DEFAULT_SONNET_MODEL="$MODEL"
           ANTHROPIC_DEFAULT_HAIKU_MODEL="$MODEL" CLAUDE_CODE_SUBAGENT_MODEL="$MODEL")
ARGS=(--model "$MODEL")
if [[ -n $TRAIT ]]; then
  ARGS+=("/run-flashp-economy $TRAIT")
fi
exec env -i "${COMMON_ENV[@]}" ${LOCAL_SESSION_ENV[@]+"${LOCAL_SESSION_ENV[@]}"} "${MODEL_ENV[@]}" claude "${ARGS[@]}"
