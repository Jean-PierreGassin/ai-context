#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen keep-cwd
input="$(cat)"

case "$input" in
  *[!A-Za-z0-9_.-]rm\ * | *"worktree remove"* | *safe-remove.sh*) ;;
  *) exit 0 ;;
esac

printf '%s' "$input" | exec python3 -I -S -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" keep-cwd "$@"
