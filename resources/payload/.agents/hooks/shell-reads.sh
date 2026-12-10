#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen shell-reads
input="$(cat)"

case "$input" in
  *'"tool_name":"Bash"'*)
    printf '%s' "$input" \
      | grep -Eq '("command":"|[;&(`]|\\n|then |do |else )[[:space:]]*(cat|head|tail|sed|nl)[[:space:]]+[^<>|[:space:]]' \
      || exit 0
    ;;
esac

printf '%s' "$input" | exec python3 -I -S -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" shell-reads "$@"
