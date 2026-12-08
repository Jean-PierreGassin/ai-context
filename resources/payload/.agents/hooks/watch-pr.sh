#!/bin/sh
input="$(cat)"

case "$input" in
  *push* | *"pr create"* | *"pr ready"*) ;;
  *)
    . "$(dirname -- "$0")/log-run.sh"
    log_run watch-pr skipped "$input"
    exit 0
    ;;
esac

if ! command -v python3 >/dev/null 2>&1; then
  printf '%s\n' '{"systemMessage": "The watch-pr check did not run: python3 was not found."}'
  exit 0
fi

printf '%s' "$input" | exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" watch-pr "$@"
