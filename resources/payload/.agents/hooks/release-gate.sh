#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen release-gate
input="$(cat)"

command="$(printf '%s' "$input" | grep -oE '"command"[[:space:]]*:[[:space:]]*"([^"\\]|\\.)*"' | sed 's/\\\\\\n//g' | tr -d "\\\\\"'")"

case "$command" in
  *[Rr][Ee][Ll][Ee][Aa][Ss]* |*[Aa][Pp][Pp][Rr][Oo][Vv][Ee]* | *[Cc][Ii][Rr][Cc][Ll][Ee][Cc][Ii]*) ;;
  *) exit 0 ;;
esac

if output="$(printf '%s' "$input" | python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" release-gate "$@")"; then
  [ -z "$output" ] || printf '%s\n' "$output"
  exit 0
fi

printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "The release-gate guard could not check this command, so it is blocked. Retry it; if this keeps happening, stop and ask the user."}}'
