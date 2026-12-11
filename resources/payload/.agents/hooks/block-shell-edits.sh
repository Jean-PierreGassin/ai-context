#!/bin/sh
case "$0" in */*) hook_directory="${0%/*}" ;; *) hook_directory=. ;; esac
. "$hook_directory/log-run.sh"
mark_seen block-shell-edits
input="$(cat)"

case "$input" in
  *'<<'*) ;;
  *python* | *node* | *php* | *ruby* | *perl*)
    printf '%s' "$input" | grep -Eq -- '(python[0-9.]*|node|php|ruby|perl)( [^|;&]*)? -[A-Za-z0-9]*[cepriE]([ =]|\\|$)|(node|python[0-9.]*)( [^|;&]*)? --(eval|print)|\| *(sudo +)?(python[0-9.]*|node|php|ruby|perl)( |\\|")' || exit 0
    ;;
  *) exit 0 ;;
esac

printf '%s' "$input" | exec python3 -I -X pycache_prefix="${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks" "$(dirname "$0")/agent_hooks/main.py" block-shell-edits "$@"
