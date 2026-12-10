#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen merge-gate
input="$(cat)"

case "${CLAUDE_CODE_ENTRYPOINT:-}" in
  sdk-* | mcp) ;;
  *) exit 0 ;;
esac

command="$(printf '%s' "$input" | grep -oE '"command"[[:space:]]*:[[:space:]]*"([^"\\]|\\.)*"')"

case "$command" in
  *merge* | *Merge* | *push*) ;;
  *) exit 0 ;;
esac

printf '%s' "$input" | exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" merge-gate "$@"
