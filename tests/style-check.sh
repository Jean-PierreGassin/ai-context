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
export XDG_CACHE_HOME="$temporary_root/cache"
export AGENTS_LINTERS=off
export XDG_CONFIG_HOME="$temporary_root/config"
mkdir -p "$XDG_CONFIG_HOME/agents"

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
output="$(ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$temporary_root/Order.php" "$temporary_root/guard.ts" "$temporary_root/notes.md")" || status=$?

expect 'a php change gets the php rules' 'Order.php:5 forceFill' "$output"
expect 'a script change gets the script rules' 'guard.ts:1 if without braces' "$output"
expect_absent 'a file type without rules is skipped' 'notes.md' "$output"
expect 'findings share one header' '^Fix each, or keep it' "$output"

printf 'strict forceFill\n' >"$XDG_CONFIG_HOME/agents/style-check"
output="$(ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$temporary_root/Order.php" "$temporary_root/guard.ts")" || true
expect 'a finding of a strict rule has no keep option' $'cannot be kept:\n- [^\n]*Order.php:5 forceFill' "$output"
expect 'other findings can still be kept' $'^Fix each, or keep it[^\n]*\n- [^\n]*guard.ts:1 if without braces' "$output"
rm "$XDG_CONFIG_HOME/agents/style-check"

if ((status != 1)); then
  printf 'FAIL findings exit 1: got %s\n' "$status" >&2
  failures=$((failures + 1))
fi

status=0
output="$(ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$temporary_root/notes.md")" || status=$?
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

output="$(ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$temporary_root/src/utils/dates.ts" "$temporary_root/app/Services/Billing.php" "$temporary_root/services/billing/invoice.ts" "$temporary_root/src/helpers/old.ts" || true)"
expect 'a new file in a utils folder is flagged' 'utils/dates.ts:1 new file in a utils/services/common/helpers folder' "$output"
expect 'a new file in a Services folder is flagged' 'Services/Billing.php:1 new file in a utils/services/common/helpers folder' "$output"
expect_absent 'a services folder above the parent is silent' 'invoice.ts' "$output"
expect_absent 'an edit to an existing helper is silent' 'old.ts' "$output"

mkdir -p "$temporary_root/code"
printf 'pub fn ready() -> bool {\n    // always ready\n    true\n}\n\n/// Parses the input.\npub fn parse() {}\n' >"$temporary_root/code/flagged.rs"
cat >"$temporary_root/code/clean.rs" <<'EOF'
#[derive(Debug)]
pub struct Reader<'a> {
    source: &'a str,
}

pub fn read<'a>(reader: &Reader<'a>) -> Result<usize, std::io::Error> {
    let size = std::fs::read(reader.source)?.len() + other::size()?;
    let url = "https://example.com//path";
    let quote = '"';

    Ok(if size > 0 { size } else { url.len() })
}
EOF
printf 'package main\n\nfunc ready() bool {\n\treturn true // always\n}\n' >"$temporary_root/code/flagged.go"
cat >"$temporary_root/code/clean.go" <<'EOF'
//go:build linux

package main

var pattern = `https://example.com//path`

func size(values map[string]int) int {
	total := 0

	for _, value := range values {
		total += value
	}

	return total
}

func ExampleSize() {
	size(nil)
	// Output: 0
}
EOF
printf '// Code generated by a tool. DO NOT EDIT.\n\npackage main\n\n// Size is generated.\nfunc Size() int { return 1 }\n' >"$temporary_root/code/generated.go"
printf '{"comment": "// not code"}\n' >"$temporary_root/code/data.json"

for file in flagged.rs clean.rs flagged.go clean.go generated.go data.json; do
  awk -v path="$temporary_root/code/$file" '{ print path ":" NR }' "$temporary_root/code/$file"
done >"$temporary_root/added"

output="$(ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$temporary_root"/code/* || true)"
expect 'a comment in Rust is flagged' 'flagged.rs:2 comment' "$output"
expect 'a doc comment in Rust is flagged' 'flagged.rs:6 comment' "$output"
expect 'a trailing comment in Go is flagged' 'flagged.go:4 comment' "$output"
expect_absent 'clean Rust passes' 'clean.rs' "$output"
expect_absent 'clean Go passes' 'clean.go' "$output"
expect_absent 'a generated file is skipped' 'generated.go' "$output"
expect_absent 'a data file is skipped' 'data.json' "$output"
expect_absent 'Rust and Go get no script-only rules' 'ternary|braces' "$output"

printf 'package main\n\nfunc pick(ready bool) int {\n\tif ready {\n\t\treturn 1\n\t} else {\n\t\treturn 0\n\t}\n}\n' >"$temporary_root/code/pick.go"
awk -v path="$temporary_root/code/pick.go" '{ print path ":" NR }' "$temporary_root/code/pick.go" >"$temporary_root/added"
output="$(ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$temporary_root/code/pick.go" || true)"
expect 'the structure rules run on every code file' 'pick.go:6 else after an early exit' "$output"

printf 'if (ready) return;\n' >"$temporary_root/guard.ts"
printf '%s:1\n' "$temporary_root/guard.ts" >"$temporary_root/added"
older_python='import runpy, sys; sys.version_info = (3, 9, 6); sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")'
output="$(ADDED_LINES="$temporary_root/added" python3 -I -B -c "$older_python" "$check" "$temporary_root/guard.ts" 2>&1 || true)"
expect 'a Python older than 3.11 still runs the regex rules' 'guard.ts:1 if without braces' "$output"
expect 'a Python older than 3.11 says the linters were skipped' 'linters need Python 3.11 or newer' "$output"
expect_absent 'a Python older than 3.11 does not crash' 'Traceback' "$output"

if ((failures > 0)); then
  exit 1
fi

printf 'style-check tests passed\n'
