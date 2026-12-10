#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen block-sed-in-place
input="$(cat)"

case "$input" in
  *[!A-Za-z0-9_.-]sed[!A-Za-z0-9_.-]* | *'\n'sed[!A-Za-z0-9_.-]* | *'\t'sed[!A-Za-z0-9_.-]*) ;;
  *) exit 0 ;;
esac

printf '%s' "$input" | grep -Eq -- '([ "'\''=]|\\[nt])-[A-Za-z]*[iI]|--in-place' || exit 0

printf '%s' "$input" | exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" block-sed-in-place "$@"
