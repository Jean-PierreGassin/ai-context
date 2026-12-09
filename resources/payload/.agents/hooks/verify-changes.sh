#!/bin/sh
if ! command -v python3 >/dev/null 2>&1; then
  printf '%s\n' '{"systemMessage": "The verify-changes check did not run: python3 was not found."}'
  case "${1:-}" in
    handoff) exit 1 ;;
  esac
  exit 0
fi

exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" verify-changes "$@"
