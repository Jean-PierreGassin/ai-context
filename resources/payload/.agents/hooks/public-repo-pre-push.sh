#!/bin/sh
set -eu
guard="$HOME/.agents/hooks/public-repo-guard.sh"
chained="$(dirname "$0")/pre-push.chained"
updates="$(mktemp)" || exit 1
trap 'rm -f "$updates"' EXIT
cat >"$updates"

if [ ! -f "$guard" ]; then
  printf 'The public repository guard is missing at %s. Run ai-context install --global, then retry.\n' "$guard" >&2
  exit 1
fi

sh "$guard" pre-push "$@" <"$updates" || exit 1

if [ -x "$chained" ]; then
  "$chained" "$@" <"$updates"
fi
