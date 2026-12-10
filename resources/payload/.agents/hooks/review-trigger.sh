#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen review-trigger
input="$(cat)"
unquoted="$(printf '%s' "$input" | sed 's/\\n//g' | tr -d "\\\\\"'\$")"

case "$unquoted" in
  *gh*comment*) ;;
  *) exit 0 ;;
esac

if output="$(printf '%s' "$input" | python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" review-trigger "$@")"; then
  [ -z "$output" ] || printf '%s\n' "$output"
  exit 0
fi

printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"Posting a comment as the user needs their approval."}}'
