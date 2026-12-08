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

printf '<?php\n\ndeclare(strict_types=1);\n\n$order->forceFill([]);\n' >"$temporary_root/Order.php"
printf 'if (ready) return;\n' >"$temporary_root/guard.ts"
printf '# heading\n' >"$temporary_root/notes.md"

for file in Order.php guard.ts notes.md; do
  awk -v path="$temporary_root/$file" '{ print path ":" NR }' "$temporary_root/$file"
done >"$temporary_root/added"

status=0
output="$(ADDED_LINES="$temporary_root/added" python3 -I "$check" "$temporary_root/Order.php" "$temporary_root/guard.ts" "$temporary_root/notes.md")" || status=$?

expect 'a php change gets the php rules' 'Order.php:5 forceFill' "$output"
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

mkdir -p "$temporary_root/src/utils" "$temporary_root/app/Services" "$temporary_root/services/billing" "$temporary_root/src/helpers"
printf 'export const today = 1;\n' >"$temporary_root/src/utils/dates.ts"
printf '<?php\n\ndeclare(strict_types=1);\n' >"$temporary_root/app/Services/Billing.php"
printf 'export const total = 1;\n' >"$temporary_root/services/billing/invoice.ts"
printf 'export const first = 1;\nexport const second = 2;\n' >"$temporary_root/src/helpers/old.ts"

for file in src/utils/dates.ts app/Services/Billing.php services/billing/invoice.ts; do
  awk -v path="$temporary_root/$file" '{ print path ":" NR }' "$temporary_root/$file"
done >"$temporary_root/added"
printf '%s:2\n' "$temporary_root/src/helpers/old.ts" >>"$temporary_root/added"

output="$(ADDED_LINES="$temporary_root/added" python3 -I "$check" "$temporary_root/src/utils/dates.ts" "$temporary_root/app/Services/Billing.php" "$temporary_root/services/billing/invoice.ts" "$temporary_root/src/helpers/old.ts" || true)"
expect 'a new file in a utils folder is flagged' 'utils/dates.ts:1 new file in a utils/services/common/helpers folder' "$output"
expect 'a new file in a Services folder is flagged' 'Services/Billing.php:1 new file in a utils/services/common/helpers folder' "$output"
expect_absent 'a services folder above the parent is silent' 'invoice.ts' "$output"
expect_absent 'an edit to an existing helper is silent' 'old.ts' "$output"

if ((failures > 0)); then
  exit 1
fi

printf 'style-check tests passed\n'
