#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen change-proof
input="$(cat)"

case "$input" in
  *'"tool_name":"Read"'*)
    printf '%s' "$input" | grep -Eiq '"file_path":"[^"]*\.(png|jpe?g|gif|webp)"' || exit 0
    ;;
esac

printf '%s' "$input" | exec python3 -I -S -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" change-proof "$@"
