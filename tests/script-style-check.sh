#!/usr/bin/env bash
# shellcheck disable=SC2016 # fixtures hold literal backticks and $variables
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-script-style-check-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly check="$repository_root/resources/payload/.agents/checks/script-style-check.py"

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

run_check() {
  local file="$temporary_root/$1" content="$2"

  shift 2
  mkdir -p "$(dirname -- "$file")"
  printf '%b' "$content" >"$file"
  awk -v path="$file" '{ print path ":" NR }' "$file" >"$temporary_root/added"
  ADDED_LINES="$temporary_root/added" python3 -I "$check" "$@" "$file" || true
}

output="$(run_check guard.ts 'export function total(items: number[]): number {\n  if (items.length === 0) return 0;\n\n  if (items.length === 1) {\n    return items[0];\n  }\n\n  return items.reduce((sum, item) => sum + item, 0);\n}\n')"
expect 'an if without braces is flagged' 'guard.ts:2 if without braces' "$output"
expect_absent 'a braced if is silent' 'guard.ts:4 ' "$output"

output="$(run_check Panel.vue '<script setup lang="ts">\n// load the orders first\nconst orders = useOrders();\n/* eslint-disable vue/no-v-html */\n// @ts-expect-error untyped module\nimport legacy from "legacy";\n</script>\n\n<template>\n  <!-- the order list -->\n  <OrderList :orders="orders" />\n</template>\n')"
expect 'a line comment in a script is flagged' 'Panel.vue:2 comment' "$output"
expect_absent 'a lint directive is silent' 'Panel.vue:4 ' "$output"
expect_absent 'a type directive is silent' 'Panel.vue:5 ' "$output"
expect 'a template comment is flagged' 'Panel.vue:10 comment' "$output"

export XDG_CONFIG_HOME="$temporary_root/config"
mkdir -p "$XDG_CONFIG_HOME/agents" "$temporary_root/shop" "$temporary_root/other"
printf 'camel-case-constants shop-*\n' >"$XDG_CONFIG_HOME/agents/style-check"
git -C "$temporary_root/shop" init -q
git -C "$temporary_root/shop" remote add origin git@github.com:example/shop-front.git
git -C "$temporary_root/other" init -q
git -C "$temporary_root/other" remote add origin https://github.com/example/back-office.git

output="$(run_check shop/utils/constants.ts 'export const RETRY_DELAY_MS = 300;\nexport const sortChoices = ["a", "b"];\nconst MAX = 5;\n')"
expect 'a screaming constant is flagged in a configured repository' 'constants.ts:1 SCREAMING_SNAKE_CASE constant' "$output"
expect_absent 'a camelCase constant is silent' 'constants.ts:2 ' "$output"
expect 'a single-word screaming constant is flagged' 'constants.ts:3 SCREAMING_SNAKE_CASE' "$output"

output="$(run_check other/resources/constants.js 'export const RETRY_DELAY_MS = 300;\n')"
expect_absent 'constant casing is only checked in configured repositories' 'SCREAMING_SNAKE_CASE' "$output"

rm "$XDG_CONFIG_HOME/agents/style-check"
output="$(run_check shop/utils/settings.ts 'export const RETRY_DELAY_MS = 300;\n')"
expect_absent 'without settings no repository checks constant casing' 'SCREAMING_SNAKE_CASE' "$output"

output="$(run_check run.sh '#!/usr/bin/env bash\n# shellcheck disable=SC2016\n# start the services\nset -euo pipefail\necho "#not a comment"\n')"
expect_absent 'a shebang is silent' 'run.sh:1 ' "$output"
expect_absent 'a shellcheck directive is silent' 'run.sh:2 ' "$output"
expect 'a shell comment is flagged' 'run.sh:3 comment' "$output"
expect_absent 'a hash inside a string is silent' 'run.sh:5 ' "$output"

output="$(run_check Taskfile.yml 'version: "3"\n# shared tasks\ntasks:\n  up:\n    cmds:\n      - echo up # start\n')"
expect 'a yaml comment is flagged' 'Taskfile.yml:2 comment' "$output"
expect 'a trailing yaml comment is flagged' 'Taskfile.yml:6 comment' "$output"

output="$(run_check multiline.ts 'const total = price\n  * quantity;\nconst notes = `\n// not a comment\n* item\n`;\nconst rate = 2; // per hour\nconst link = "https://example.com";\n// Return type: string\nif (ready) // when loaded\n{\n  start();\n}\n')"
expect_absent 'a continued expression is not a comment' 'multiline.ts:2 ' "$output"
expect_absent 'template literal lines are not comments' 'multiline.ts:[45] ' "$output"
expect 'a trailing comment is flagged' 'multiline.ts:7 comment' "$output"
expect_absent 'a url is not a comment' 'multiline.ts:8 ' "$output"
expect 'a comment mentioning a directive word is still a comment' 'multiline.ts:9 comment' "$output"
expect_absent 'a braced if with a trailing comment is not braceless' 'multiline.ts:10 if without braces' "$output"

output="$(run_check heredoc.sh '#!/usr/bin/env bash\ncat <<EOF\n# Title\nEOF\n')"
expect_absent 'heredoc content is not a comment' 'heredoc.sh:3 ' "$output"

output="$(run_check module.py 'def run():\n    """Run it.\n\n    # Heading\n    """\n    return 1\n')"
expect_absent 'docstring content is not a comment' 'module.py:4 ' "$output"

output="$(ADDED_LINES=/dev/null python3 -I "$check" "$temporary_root/gone.ts" 2>&1 || true)"
expect_absent 'a deleted file does not crash' 'Traceback' "$output"

if ((failures > 0)); then
  exit 1
fi

printf 'script-style-check tests passed\n'
