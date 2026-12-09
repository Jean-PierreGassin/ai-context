#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-state-isolation-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly home="$temporary_root/home"
readonly state="$home/.local/state"
failures=0

while IFS= read -r test_file; do
  [[ "$test_file" == "${BASH_SOURCE[0]##*/}" ]] && continue
  mkdir -p "$home"
  runner=bash
  [[ "$test_file" == *.py ]] && runner=python3

  if ! (cd "$repository_root" && env -u XDG_STATE_HOME HOME="$home" PYTHONDONTWRITEBYTECODE=1 "$runner" "tests/$test_file" >"$temporary_root/output" 2>&1); then
    printf 'FAIL %s did not pass under an empty home:\n' "$test_file" >&2
    tail -n 5 "$temporary_root/output" >&2
    failures=$((failures + 1))
  fi

  if [[ -d "$state" ]] && [[ -n "$(find "$state" -type f -print -quit)" ]]; then
    printf 'FAIL %s wrote to the user state directory:\n' "$test_file" >&2
    find "$state" -type f >&2
    failures=$((failures + 1))
  fi

  rm -rf "$home"
done < <(cd "$repository_root/tests" && grep -l 'agents/hooks' -- *.sh *.py)

if ((failures > 0)); then
  exit 1
fi

printf 'state isolation tests passed\n'
