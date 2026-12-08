#!/bin/sh
input="$(cat)"

case "$input" in
  *'"tool_name":"Bash"'*)
    case "$input" in
      *[!A-Za-z0-9_.-]cat\ * | *[!A-Za-z0-9_.-]head\ * | *[!A-Za-z0-9_.-]tail\ * | *[!A-Za-z0-9_.-]sed\ * | *[!A-Za-z0-9_.-]nl\ *) ;;
      *) exit 0 ;;
    esac
    ;;
esac

printf '%s' "$input" | exec python3 -I -S -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" shell-reads "$@"
