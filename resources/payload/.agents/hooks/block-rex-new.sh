#!/bin/sh
input="$(cat)"

case "$input" in
  *rex*new*) ;;
  *) exit 0 ;;
esac

for word in rex new '(claude|codex)'; do
  printf '%s' "$input" | grep -Eq -- "(^|[^A-Za-z0-9_.-])$word([^A-Za-z0-9_.-]|\$)" || exit 0
done

printf '%s' "$input" | exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" block-rex-new "$@"
