#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen explain-tool-errors
input="$(cat)"

case "$input" in
  *"stat: "* | *"cp: invalid option"*) ;;
  *) exit 0 ;;
esac

printf '%s' "$input" | exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" explain-tool-errors "$@"
