#!/usr/bin/env bash
# shellcheck disable=SC2016 # fixtures hold literal $variables
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-style-check-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly check="$repository_root/resources/payload/.agents/checks/style-check.py"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

expect_absent() {
  local label="$1" pattern="$2" output="$3"

  if [[ ! "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

printf '<?php\n\ndeclare(strict_types=1);\n\n$ticket->forceFill([]);\n' >"$temporary_root/Ticket.php"
printf 'if (ready) return;\n' >"$temporary_root/guard.ts"
printf '# heading\n' >"$temporary_root/notes.md"

for file in Ticket.php guard.ts notes.md; do
  awk -v path="$temporary_root/$file" '{ print path ":" NR }' "$temporary_root/$file"
done >"$temporary_root/added"

status=0
output="$(ADDED_LINES="$temporary_root/added" python3 -I "$check" "$temporary_root/Ticket.php" "$temporary_root/guard.ts" "$temporary_root/notes.md")" || status=$?

expect 'a php change gets the php rules' 'Ticket.php:5 forceFill' "$output"
expect 'a script change gets the script rules' 'guard.ts:1 if without braces' "$output"
expect_absent 'a file type without rules is skipped' 'notes.md' "$output"
expect 'findings share one header' '^Fix each, or keep it' "$output"

if ((status != 1)); then
  printf 'FAIL findings exit 1: got %s\n' "$status" >&2
  failures=$((failures + 1))
fi

status=0
output="$(ADDED_LINES="$temporary_root/added" python3 -I "$check" "$temporary_root/notes.md")" || status=$?
expect_absent 'no findings print nothing' '.' "$output"

if ((status != 0)); then
  printf 'FAIL no findings exit 0: got %s\n' "$status" >&2
  failures=$((failures + 1))
fi

if ((failures > 0)); then
  exit 1
fi

printf 'style-check tests passed\n'
