#!/bin/sh
run() {
  exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" public-repo-guard "$@"
}

case "${1:-}" in
  pre-push | visibility) run "$@" ;;
esac

input="$(cat)"
unquoted="$(printf '%s' "$input" | tr -d "\\\\\"'")" || unquoted="$input"

case "$unquoted" in
  *[gG][hH]* | *[pP][uU][sS][hH]*) ;;
  *) exit 0 ;;
esac

printf '%s' "$input" | run "$@"
