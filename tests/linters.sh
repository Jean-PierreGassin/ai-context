#!/usr/bin/env bash
# shellcheck disable=SC2016 # fixtures hold literal $variables
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-linters-test.XXXXXX")"
temporary_root="$(cd -- "$temporary_root" && pwd -P)"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly linters="$repository_root/resources/payload/.agents/linters/linters.py"
readonly style_check="$repository_root/resources/payload/.agents/checks/style-check.py"
export XDG_CACHE_HOME="$temporary_root/cache"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
unset AGENTS_LINTERS VERIFY_CHANGES_PHASE VERIFY_CHANGES_NOTICES
readonly bare_bin="$temporary_root/bare-bin"
mkdir -p "$bare_bin"
for tool in python3 git node bash; do
  ln -s "$(command -v "$tool")" "$bare_bin/$tool"
done

failures=0
skipped=()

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

skip() {
  printf 'SKIP %s\n' "$1"
  skipped+=("$1")
}

added_all() {
  local file

  : >"$temporary_root/added"

  for file in "$@"; do
    awk -v path="$file" '{ print path ":" NR }' "$file" >>"$temporary_root/added"
  done
}

added_lines() {
  local file="$1" number

  shift
  : >"$temporary_root/added"

  for number in "$@"; do
    printf '%s:%s\n' "$file" "$number" >>"$temporary_root/added"
  done
}

run_in() {
  local directory="$1" phase="$2" script="$3"

  shift 3
  (cd "$directory" && ADDED_LINES="$temporary_root/added" VERIFY_CHANGES_PHASE="$phase" python3 -I -B "$script" "$@" || true)
}

lint_in() {
  local directory="$1" phase="$2" status=0

  shift 2
  (cd "$directory" && ADDED_LINES="$temporary_root/added" VERIFY_CHANGES_PHASE="$phase" python3 -I -B "$linters" check "$@" 2>/dev/null) || status=$?
  printf '%s' "$status" >"$temporary_root/lint-status"
}

lint_failed() {
  [[ -z "$1" && "$(cat "$temporary_root/lint-status")" == 2 ]]
}

new_project() {
  local project="$1"

  mkdir -p "$project"
  git -C "$project" init -q
}

commit_fixtures() {
  git -C "$1" add -A
  git -C "$1" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q -m fixtures
}

untracked_outside_fixtures() {
  git -C "$1" status --porcelain --untracked-files=all | grep -v -E "$2" || true
}

readonly stub_project="$temporary_root/stub-php"
new_project "$stub_project"
mkdir -p "$stub_project/app" "$stub_project/vendor/bin"
printf 'parameters:\n    level: 4\n' >"$stub_project/phpstan.neon"
cat >"$stub_project/app/Order.php" <<'EOF'
<?php

final class Order
{
    public function deep(array $orders): void
    {
        foreach ($orders as $order) {
            if ($order) {
                foreach ($order as $line) {
                    if ($line) {
                        while ($line) {
                            $line = $this->label($line ? 1 : 0);
                        }
                    }
                }
            }
        }
    }

    public function save(): void
    {
        $this->forceFill([]);
    }
}
EOF

cat >"$stub_project/vendor/bin/phpstan" <<'EOF'
#!/usr/bin/env bash
configuration=""

while (($# > 0)); do
  if [[ "$1" == "-c" ]]; then
    configuration="$2"
  fi

  shift
done

[[ -z "${STUB_SLEEP:-}" ]] || sleep "$STUB_SLEEP"
printf '%s\n' "$configuration" >>"$STUB_RECORD/phpstan-configurations"
printf 'ran\n' >>"$STUB_RECORD/phpstan-runs"
cp "$configuration" "$STUB_RECORD/used.neon"

if [[ -n "${STUB_BROKEN:-}" ]]; then
  printf 'Fatal error: something broke\n'
  exit 255
fi

file="$PWD/app/Order.php"
printf '{"totals":{"errors":0,"file_errors":6},"files":{"%s":{"errors":6,"messages":[' "$file"
printf '{"message":"File analysed by the personal rules.","line":1,"identifier":"personal.analysed"},'
printf '{"message":"Control structure nested 4 levels deep, more than 3.","line":10,"identifier":"personal.controlNesting"},'
printf '{"message":"Control structure nested 5 levels deep, more than 3.","line":11,"identifier":"personal.controlNesting"},'
printf '{"message":"Ternary operator.","line":12,"identifier":"personal.ternary"},'
printf '{"message":"Counter method Order::bump() on a model.","line":5,"identifier":"personal.modelCounterMethod"},'
printf '{"message":"A project finding.","line":12,"identifier":"method.notFound"}'
printf ']}},"errors":[]}\n'
exit 1
EOF
chmod +x "$stub_project/vendor/bin/phpstan"
cp "$stub_project/vendor/bin/phpstan" "$temporary_root/phpstan-stub"
export STUB_RECORD="$temporary_root/stub-record"
mkdir -p "$STUB_RECORD"
readonly order="$stub_project/app/Order.php"

added_all "$order"
output="$(run_in "$stub_project" turn "$style_check" "$order")"
expect 'a linter finding is rewritten to the rule message' 'app/Order.php:10 nested 4 control levels deep, more than 3 \(return early or extract a function\): if \(\$line\) \{' "$output"
expect_absent 'blocks inside a reported block are not reported again' 'app/Order.php:11 ' "$output"
expect 'a ternary finding keeps the rule message' 'app/Order.php:12 ternary \(use \?\?, match or a guard\)' "$output"
expect 'a personal rule without a regex twin is passed through' 'app/Order.php:5 Counter method Order::bump\(\) on a model' "$output"
expect_absent 'the project'"'"'s own findings are left to its own checks' 'A project finding' "$output"
expect 'the project configuration is included' 'phpstan\.neon' "$(cat "$STUB_RECORD/used.neon")"
expect_absent 'the project sets its own level' 'level:' "$(cat "$STUB_RECORD/used.neon")"
expect 'the personal rules are registered' 'ControlNestingRule' "$(cat "$STUB_RECORD/used.neon")"
expect 'the PHPStan cache goes under the cache home' "tmpDir: $XDG_CACHE_HOME/agents/linters/phpstan/" "$(cat "$STUB_RECORD/used.neon")"
expect 'nothing is written into the project' '^$' "$(untracked_outside_fixtures "$stub_project" 'app/Order.php|phpstan.neon|vendor/bin/phpstan')"
expect_absent 'the analysed marker is not a finding' 'analysed' "$output"

readonly skipped_file="$stub_project/app/Skipped.php"
printf '<?php\n\n$label = $ready ? "paid" : "open";\n' >"$skipped_file"
added_all "$order" "$skipped_file"
output="$(run_in "$stub_project" turn "$style_check" "$order" "$skipped_file")"
expect 'a file PHPStan did not analyse falls back to the regex rules' 'app/Skipped.php:3 ternary' "$output"
expect 'an analysed file beside it still uses PHPStan' 'app/Order.php:10 nested 4 control levels deep' "$output"
rm "$skipped_file"

added_lines "$order" 11 12
output="$(run_in "$stub_project" turn "$style_check" "$order")"
expect 'a deeper block is reported when the crossing block was not added' 'app/Order.php:11 nested 5 control levels deep' "$output"
expect_absent 'a finding on a line the change did not add is silent' 'app/Order.php:(5|10) ' "$output"

rm -f "$STUB_RECORD/phpstan-runs"
added_all "$order"
output="$(run_in "$stub_project" edit "$style_check" "$order")"
expect 'a slow linter does not run on an edit' '^$' "$(cat "$STUB_RECORD/phpstan-runs" 2>/dev/null || true)"
expect_absent 'the rules it covers wait for the turn instead of running as regex' 'nested|ternary' "$output"
expect 'rules no linter covers still run on an edit' 'app/Order.php:22 forceFill' "$output"

added_all "$order"
output="$(STUB_BROKEN=1 run_in "$stub_project" turn "$style_check" "$order")"
expect 'a linter that fails falls back to the regex rules' 'app/Order.php:10 nested 4 control levels deep' "$output"
expect 'the regex fallback covers the other rules too' 'app/Order.php:12 ternary' "$output"

rm -f "$STUB_RECORD/phpstan-runs"
output="$(AGENTS_LINTERS=off run_in "$stub_project" turn "$style_check" "$order")"
expect 'linters can be switched off' '^$' "$(cat "$STUB_RECORD/phpstan-runs" 2>/dev/null || true)"
expect 'switched off, the regex rules run' 'app/Order.php:10 nested 4 control levels deep' "$output"

mv "$stub_project/phpstan.neon" "$temporary_root/stub-phpstan.neon"
run_in "$stub_project" turn "$style_check" "$order" >/dev/null
expect 'without a project configuration the personal rules run at level 0' 'level: 0' "$(cat "$STUB_RECORD/used.neon")"
expect_absent 'without a project configuration nothing is included' 'includes:' "$(cat "$STUB_RECORD/used.neon")"
mv "$temporary_root/stub-phpstan.neon" "$stub_project/phpstan.neon"

rm "$stub_project/vendor/bin/phpstan"
: >"$temporary_root/notices"
output="$(PATH="$bare_bin:/usr/bin:/bin" VERIFY_CHANGES_NOTICES="$temporary_root/notices" run_in "$stub_project" turn "$style_check" "$order")"
expect 'without PHPStan the regex rules run' 'app/Order.php:10 nested 4 control levels deep' "$output"
expect 'a linter that cannot be found or installed is noted' 'phpstan is not available for PHP; regex rules only' "$(cat "$temporary_root/notices")"

readonly stub_scripts="$temporary_root/stub-ts"
new_project "$stub_scripts"
mkdir -p "$stub_scripts/node_modules/.bin" "$stub_scripts/node_modules/eslint" "$stub_scripts/src"
printf '{"name":"eslint","version":"9.39.4"}\n' >"$stub_scripts/node_modules/eslint/package.json"
printf '{"private":true}\n' >"$stub_scripts/package.json"
printf 'export function wait(ready: boolean): void {\n  if (ready)\n    return\n  setTimeout(run, 1500)\n}\n' >"$stub_scripts/src/wait.ts"
printf 'export function broken( {\n  if (ready) return\n}\n' >"$stub_scripts/src/broken.ts"
cat >"$stub_scripts/node_modules/.bin/eslint" <<'EOF'
#!/usr/bin/env bash
printf 'ran\n' >>"$STUB_RECORD/eslint-runs"
printf '%s\n' "$@" >>"$STUB_RECORD/eslint-arguments"
printf '[{"filePath":"%s/src/wait.ts","messages":[' "$PWD"
printf '{"ruleId":"personal/braceless-if","message":"Expected braces after '"'"'if'"'"'.","line":2},'
printf '{"ruleId":"personal/unnamed-literal","message":"Unnamed literal 1500.","line":4},'
printf '{"ruleId":"@typescript-eslint/no-explicit-any","message":"A team rule.","line":4}'
printf ']},{"filePath":"%s/src/broken.ts","messages":[{"ruleId":null,"fatal":true,"message":"Parsing error","line":1}]}]\n' "$PWD"
exit 1
EOF
chmod +x "$stub_scripts/node_modules/.bin/eslint"

added_all "$stub_scripts/src/wait.ts" "$stub_scripts/src/broken.ts"
output="$(run_in "$stub_scripts" edit "$style_check" "$stub_scripts/src/wait.ts" "$stub_scripts/src/broken.ts")"
expect 'the project'"'"'s own ESLint runs on an edit' 'ran' "$(cat "$STUB_RECORD/eslint-runs" 2>/dev/null || true)"
expect 'an ESLint finding is rewritten to the rule message' 'wait.ts:2 if without braces: if \(ready\)' "$output"
expect 'a magic number keeps the literal rule message' 'wait.ts:4 unnamed literal 1500 \(name it with a local variable or constant\)' "$output"
expect_absent 'team rules are left to the team' 'team rule' "$output"
expect 'a file ESLint cannot parse falls back to the regex rules' 'broken.ts:2 if without braces' "$output"

printf 'export function skip(ready: boolean): void {\n  if (ready) return\n}\n' >"$stub_scripts/src/ignored.ts"
added_all "$stub_scripts/src/wait.ts" "$stub_scripts/src/ignored.ts"
output="$(run_in "$stub_scripts" edit "$style_check" "$stub_scripts/src/wait.ts" "$stub_scripts/src/ignored.ts")"
expect 'a file ESLint did not report on falls back to the regex rules' 'ignored.ts:2 if without braces' "$output"

braceless='export function skip(ready: boolean): void {\n  if (ready) return\n}\n'
mkdir -p "$stub_scripts/vendor/lib" "$stub_scripts/node_modules/pkg" "$stub_scripts/dist" "$stub_scripts/build" "$stub_scripts/src/api" "$stub_scripts/src/builder"
foreign_files=("$stub_scripts/vendor/lib/copy.ts" "$stub_scripts/node_modules/pkg/index.ts" "$stub_scripts/dist/out.ts" "$stub_scripts/build/out.ts" "$stub_scripts/src/api/client.ts")
for file in "${foreign_files[@]}"; do
  printf '%b' "$braceless" >"$file"
done
printf '%b' "// @generated by a schema tool\n$braceless" >"$stub_scripts/src/schema.ts"
printf 'src/api/** linguist-generated\n' >"$stub_scripts/.gitattributes"
printf '{\n  "lockfileVersion": 3\n}\n' >"$stub_scripts/package-lock.json"
owned_files=("$stub_scripts/src/build.ts" "$stub_scripts/src/builder/make.ts" "$stub_scripts/src/distance.ts")
for file in "${owned_files[@]}"; do
  printf '%b' "$braceless" >"$file"
done
added_all "${foreign_files[@]}" "$stub_scripts/src/schema.ts" "$stub_scripts/package-lock.json" "${owned_files[@]}"
: >"$STUB_RECORD/eslint-arguments"
output="$(run_in "$stub_scripts" edit "$style_check" "${foreign_files[@]}" "$stub_scripts/src/schema.ts" "$stub_scripts/package-lock.json" "${owned_files[@]}")"
expect_absent 'vendor and generated files get no findings' 'vendor/|node_modules/|dist/|/build/out|api/client|schema\.ts|package-lock' "$output"
expect_absent 'vendor and generated files are not sent to the linter' 'vendor/|node_modules/pkg|dist/|/build/out|api/client|schema\.ts' "$(cat "$STUB_RECORD/eslint-arguments")"
expect 'a file named like a build folder keeps its findings' 'src/build\.ts:2 if without braces' "$output"
expect 'a folder that only starts like a build folder keeps its findings' 'builder/make\.ts:2 if without braces' "$output"
expect 'a project-excluded file keeps the regex rules' 'src/distance\.ts:2 if without braces' "$output"

readonly user_registry="$XDG_CONFIG_HOME/agents/linters"
readonly toy_project="$temporary_root/toy"
new_project "$toy_project"
mkdir -p "$user_registry" "$toy_project/tools" "$toy_project/src"
cat >"$user_registry/toy.toml" <<'EOF'
language = "Toy"
extensions = [".toy"]

[linter]
name = "toylint"
format = "pattern"
pattern = '^(?P<path>[^:]+):(?P<line>\d+):\d+: (?P<message>.+) \[(?P<rule>[\w-]+)\]$'
project = ["tools/toylint"]
arguments = ["--strict", "{files}"]

[rules]
TOY1 = "else-after-exit"
toy-length = "function-length"
TOY9 = "passthrough"

[patterns]
length = 'is (\d+) lines'
EOF
cat >"$toy_project/tools/toylint" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == --strict ]] || exit 3
printf '%s:2:5: else is redundant [TOY1]\n' "$2"
printf '%s:1:1: function is 52 lines long [toy-length]\n' "$2"
printf '%s:3:1: something the team cares about [TEAM]\n' "$2"
printf '%s:4:1: custom check said hi [TOY9]\n' "$2"
exit 1
EOF
chmod +x "$toy_project/tools/toylint"
printf 'fn main\n  else\n  team\n  custom\n' >"$toy_project/src/main.toy"
cat >"$user_registry/brick.toml" <<'EOF'
language = "Brick"
extensions = [".brick"]

[linter]
name = "bricklint"
format = "sarif"
path = "bricklint"
arguments = ["{files}"]

[rules]
"brick/braces" = "braceless-if"
EOF
mkdir -p "$temporary_root/bin"
cat >"$temporary_root/bin/bricklint" <<'EOF'
#!/usr/bin/env bash
printf '{"runs":[{"results":[{"ruleId":"brick/braces","message":{"text":"Add braces."},"locations":[{"physicalLocation":{"artifactLocation":{"uri":"%s"},"region":{"startLine":3}}}]},{"ruleId":"brick/team","message":{"text":"Team rule."},"locations":[{"physicalLocation":{"artifactLocation":{"uri":"%s"},"region":{"startLine":1}}}]}]}]}\n' "$1" "$1"
exit 1
EOF
chmod +x "$temporary_root/bin/bricklint"
printf 'wall\nif ready\n  stack\n' >"$toy_project/src/shape.brick"
added_all "$toy_project/src/main.toy" "$toy_project/src/shape.brick"
output="$(PATH="$temporary_root/bin:$PATH" run_in "$toy_project" turn "$style_check" "$toy_project/src/main.toy" "$toy_project/src/shape.brick")"
expect 'a language added as one entry reports its mapped rules' 'main.toy:2 else after an early exit \(drop the else and dedent its body\): else' "$output"
expect 'an entry'"'"'s own message patterns fill in the rule wording' 'main.toy:1 function of 52 lines, more than 50' "$output"
expect 'an entry can pass a linter message through' 'main.toy:4 custom check said hi' "$output"
expect_absent 'unmapped linter rules are left out' 'team cares|Team rule' "$output"
expect 'a SARIF linter found on PATH reports its mapped rules' 'shape.brick:3 if without braces: stack' "$output"

readonly hook="$repository_root/resources/payload/.agents/hooks/verify-changes.sh"
readonly hook_project="$temporary_root/hook-php"
git init -q -b main "$hook_project"
printf 'parameters:\n    level: 4\n' >"$hook_project/phpstan.neon"
mkdir -p "$hook_project/app" "$hook_project/vendor/bin"
printf 'vendor/\n' >"$hook_project/.gitignore"
commit_fixtures "$hook_project"
git -C "$hook_project" update-ref refs/remotes/origin/main HEAD
git -C "$hook_project" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main
git -C "$hook_project" switch -q -c deep-order
cp "$order" "$hook_project/app/Order.php"
cp "$temporary_root/phpstan-stub" "$hook_project/vendor/bin/phpstan"
commit_fixtures "$hook_project"
output="$(cd "$hook_project" && XDG_STATE_HOME="$temporary_root/state" sh "$hook" handoff 2>&1 || true)"
expect 'a handoff reports linter findings in the rule wording' 'Handoff checks failed.*app/Order.php:10 nested 4 control levels deep' "$output"
expect_absent 'a handoff leaves the project'"'"'s own findings out' 'A project finding' "$output"

readonly turn_project="$temporary_root/turn-php"
git init -q -b main "$turn_project"
mkdir -p "$turn_project/app" "$turn_project/vendor/bin"
printf 'parameters:\n    level: 4\n' >"$turn_project/phpstan.neon"
printf 'vendor/\n' >"$turn_project/.gitignore"
cp "$temporary_root/phpstan-stub" "$turn_project/vendor/bin/phpstan"
commit_fixtures "$turn_project"
write_event='{"session_id":"lint","tool_name":"Write","tool_use_id":"write","cwd":"'"$turn_project"'","tool_input":{"file_path":"'"$turn_project"'/app/Order.php"}}'
rm -f "$STUB_RECORD/phpstan-runs"
(cd "$turn_project" && printf '%s' "$write_event" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" before-tool)
cp "$order" "$turn_project/app/Order.php"
output="$(cd "$turn_project" && printf '%s' "$write_event" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" edit)"
expect 'PHPStan waits for the turn after an edit through the hook' '^$' "$(cat "$STUB_RECORD/phpstan-runs" 2>/dev/null || true)"
expect_absent 'the rules PHPStan covers wait with it' 'nested|ternary' "$output"
output="$(cd "$turn_project" && printf '{"session_id":"lint","cwd":"%s"}' "$turn_project" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" turn)"
expect 'PHPStan runs at the end of the turn through the hook' 'ran' "$(cat "$STUB_RECORD/phpstan-runs" 2>/dev/null || true)"
expect 'a turn reports linter findings in the rule wording' '"decision": "block".*app/Order.php:10 nested 4 control levels deep' "$output"

rm -f "$STUB_RECORD/phpstan-runs" "$STUB_RECORD/phpstan-configurations"
started_at="$(date +%s)"
output="$(cd "$turn_project" && printf '{"session_id":"warm","cwd":"%s","hook_event_name":"SessionStart","source":"startup"}' "$turn_project" | STUB_SLEEP=3 XDG_STATE_HOME="$temporary_root/state" sh "$hook" session-start)"
expect 'the session-start warm-up returns at once' '^[0-2]$' "$(($(date +%s) - started_at))"
expect 'the session-start warm-up prints nothing' '^$' "$output"
sleep 1
(cd "$turn_project" && printf '{"session_id":"warm-again","cwd":"%s"}' "$turn_project" | STUB_SLEEP=3 XDG_STATE_HOME="$temporary_root/state" sh "$hook" session-start)
for _ in $(seq 1 50); do
  [[ -s "$STUB_RECORD/phpstan-runs" ]] && break
  sleep 0.2
done
sleep 4
expect 'the warm-up runs PHPStan in the background' 'ran' "$(cat "$STUB_RECORD/phpstan-runs" 2>/dev/null || true)"
expect 'a second warm-up skips a repository already warming' '^1$' "$(wc -l <"$STUB_RECORD/phpstan-runs" | tr -d ' ')"
expect 'the warm-up lock lives in the state directory' 'warm-' "$(ls "$temporary_root/state/agents/linters" 2>/dev/null || true)"
expect 'no warm-up is left running' '^$' "$(pgrep -f "linters.py warm $turn_project" || true)"
(cd "$turn_project" && printf '{"session_id":"warm-turn","cwd":"%s"}' "$turn_project" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" turn) >/dev/null
expect 'the warm-up uses the turn check'"'"'s configuration and cache' '^1$' "$(sort -u "$STUB_RECORD/phpstan-configurations" | wc -l | tr -d ' ')"
expect 'the turn ran after the warm-up' '^2$' "$(wc -l <"$STUB_RECORD/phpstan-configurations" | tr -d ' ')"
rm -f "$STUB_RECORD/phpstan-runs"
(cd "$turn_project" && printf '{"session_id":"warm-off","cwd":"%s"}' "$turn_project" | AGENTS_LINTERS=off XDG_STATE_HOME="$temporary_root/state" sh "$hook" session-start)
sleep 1
expect 'the warm-up stays off with the personal linters' '^$' "$(cat "$STUB_RECORD/phpstan-runs" 2>/dev/null || true)"

readonly stub_bin="$temporary_root/stub-bin"
readonly empty_home="$temporary_root/home"
mkdir -p "$stub_bin" "$empty_home"
cat >"$stub_bin/npm" <<'EOF'
#!/usr/bin/env bash
printf '%s home=%s cache=%s\n' "$*" "$HOME" "${npm_config_cache:-}" >>"$STUB_RECORD/npm-calls"
ls >>"$STUB_RECORD/npm-files"
[[ -z "${STUB_OFFLINE:-}" ]] || exit 1
mkdir -p node_modules/eslint/bin
cat >node_modules/eslint/bin/eslint.js <<'STUB'
const path = require("node:path");
const files = process.argv.slice(2).filter((argument) => argument.endsWith(".ts"));
const messages = [
  { ruleId: "personal/braceless-if", message: "Expected braces after 'if'.", line: 2 },
  { ruleId: "personal/else-after-exit", message: "Unnecessary else.", line: 4 },
];
console.log(JSON.stringify(files.map((file) => ({ filePath: path.resolve(file), messages }))));
process.exit(1);
STUB
EOF
cat >"$stub_bin/uv" <<'EOF'
#!/usr/bin/env bash
printf '%s home=%s cache=%s\n' "$*" "$HOME" "${UV_CACHE_DIR:-}" >>"$STUB_RECORD/uv-calls"
ls >>"$STUB_RECORD/uv-files"
[[ -z "${STUB_OFFLINE:-}" ]] || exit 1
while [[ "$1" != --target ]]; do shift; done
mkdir -p "$2/bin"
cat >"$2/bin/ruff" <<'STUB'
#!/usr/bin/env bash
file="${!#}"
if [[ " $* " == *" --show-files "* ]]; then
  printf '%s/%s\n' "$PWD" "$file"
  exit 0
fi
printf '[{"filename":"%s/%s","code":"RET505","message":"Unnecessary else","location":{"row":2}}]\n' "$PWD" "$file"
exit 1
STUB
chmod +x "$2/bin/ruff"
EOF
readonly phpstan_phar="$temporary_root/phpstan.phar"
cat >"$phpstan_phar" <<'EOF'
printf '%s\n' "$*" >"$STUB_RECORD/pinned-phpstan-arguments"
while [[ "$1" != -c ]]; do shift; done
cp "$2" "$STUB_RECORD/pinned.neon"
file="$PWD/${!#}"
printf '{"totals":{"errors":0,"file_errors":2},"files":{"%s":{"errors":2,"messages":[' "$file"
printf '{"message":"File analysed by the personal rules.","line":1,"identifier":"personal.analysed"},'
printf '{"message":"Ternary operator.","line":3,"identifier":"personal.ternary"}'
printf ']}},"errors":[]}\n'
exit 1
EOF
readonly bundled_php="$repository_root/resources/payload/.agents/linters/registry/php.toml"
phar_entry() {
  sed -e "s|^url = .*|url = \"file://$phpstan_phar\"|" -e "s|^sha256 = .*|sha256 = \"$1\"|" "$bundled_php" >"$user_registry/php.toml"
}
phar_entry "$(shasum -a 256 "$phpstan_phar" | cut -d ' ' -f 1)"
printf '#!/usr/bin/env bash\nexec bash "$@"\n' >"$stub_bin/php"
chmod +x "$stub_bin/npm" "$stub_bin/uv" "$stub_bin/php"

readonly provision_project="$temporary_root/provision"
new_project "$provision_project"
mkdir -p "$provision_project/src"
printf '{"private":true}\n' >"$provision_project/package.json"
printf 'export function pick(ready: boolean): string {\n  if (ready) {\n    return "now"\n  } else {\n    return "later"\n  }\n}\n' >"$provision_project/src/pick.ts"
printf 'def pick(ready):\n    if ready:\n        return "now"\n    else:\n        return "later"\n' >"$provision_project/src/pick.py"
printf "<?php\n\n\$label = 'a';\n" >"$provision_project/src/pick.php"
commit_fixtures "$provision_project"
readonly provision_files=("$provision_project/src/pick.ts" "$provision_project/src/pick.py" "$provision_project/src/pick.php")

provision_run() {
  local phase="$1"

  shift
  (cd "$provision_project" && HOME="$empty_home" PATH="$stub_bin:$bare_bin:/usr/bin:/bin" XDG_CACHE_HOME="$temporary_root/provision-cache" \
    ADDED_LINES="$temporary_root/added" VERIFY_CHANGES_PHASE="$phase" VERIFY_CHANGES_NOTICES="$temporary_root/notices" "$@" \
    python3 -I -B "$style_check" "${provision_files[@]}" || true)
}

installer_calls() {
  cat "$STUB_RECORD/npm-calls" "$STUB_RECORD/uv-calls" 2>/dev/null | wc -l | tr -d ' '
}

readonly pinned_tools="$temporary_root/provision-cache/agents/linters/tools"
rm -f "$STUB_RECORD"/*-calls "$temporary_root/notices"
added_all "${provision_files[@]}"
output="$(provision_run edit)"
expect 'nothing is installed during an edit' '^0$' "$(installer_calls)"
expect_absent 'the rules a pinned linter covers wait for the handoff' 'pick.(ts|py):4 else after' "$output"

started_at="$(date +%s)"
output="$(provision_run turn)"
expect 'nothing is installed at a turn' '^0$' "$(installer_calls)"
expect 'a turn does not wait on an install' '^[0-2]$' "$(($(date +%s) - started_at))"
expect 'nothing is downloaded at a turn' '^$' "$(ls "$pinned_tools/phpstan" 2>/dev/null || true)"
expect_absent 'the rules a pinned linter covers wait for the handoff at a turn' 'pick.(ts|py):4 else after' "$output"
expect 'a pinned linter not installed yet is noted at a turn' 'eslint is not installed yet; it installs at the handoff check, and its rules wait for it' "$(cat "$temporary_root/notices" 2>/dev/null)"

output="$(provision_run handoff)"
expect 'npm installs the pinned ESLint from its lockfile at the handoff' '^ci .*--ignore-scripts' "$(cat "$STUB_RECORD/npm-calls" 2>/dev/null)"
expect 'npm installs next to the shipped lockfile' 'package-lock.json' "$(cat "$STUB_RECORD/npm-files" 2>/dev/null)"
expect 'uv installs the pinned Ruff from hashed requirements at the handoff' 'pip install .*--target .*/provision-cache/agents/linters/tools/.* --require-hashes --only-binary :all: -r ruff.txt' "$(cat "$STUB_RECORD/uv-calls" 2>/dev/null)"
expect 'the shipped Ruff requirements carry hashes' '^ruff==.*--hash=sha256:' "$(tr -d '\n' <"$repository_root/resources/payload/.agents/linters/provision/ruff.txt" 2>/dev/null)"
expect 'the shipped ShellCheck requirements carry hashes' '^shellcheck-py==.*--hash=sha256:' "$(tr -d '\n' <"$repository_root/resources/payload/.agents/linters/provision/shellcheck.txt" 2>/dev/null)"
expect 'the bundled PHPStan is the released phar' '^url = "https://github.com/phpstan/phpstan/releases/download/[0-9.]+/phpstan.phar"$' "$(grep '^url = ' "$bundled_php")"
expect 'the bundled PHPStan phar has a SHA-256' '^sha256 = "[0-9a-f]{64}"$' "$(grep '^sha256 = ' "$bundled_php")"
expect 'the PHPStan phar is downloaded at the handoff' 'phpstan.phar' "$(ls "$pinned_tools/phpstan" 2>/dev/null || true)"
expect 'installers keep their caches under the cache home' '^2$' "$(grep -c 'cache=.*/provision-cache/agents/linters/' <(cat "$STUB_RECORD"/*-calls))"
expect 'the pinned ESLint is used' 'pick.ts:2 if without braces' "$output"
expect 'the pinned Ruff is used' 'pick.py:2 else after an early exit' "$output"
expect 'the pinned PHPStan is used' 'pick.php:3 ternary' "$output"
expect 'the pinned PHPStan runs the personal rules alone' 'level: 0' "$(cat "$STUB_RECORD/pinned.neon")"
expect_absent 'the pinned PHPStan includes no project configuration' 'includes:' "$(cat "$STUB_RECORD/pinned.neon")"
expect 'the pinned PHPStan checks only the changed file' 'src/pick.php$' "$(cat "$STUB_RECORD/pinned-phpstan-arguments")"

output="$(provision_run turn)"
expect 'a pinned linter is installed once' '^2$' "$(installer_calls)"
expect 'an installed pinned linter runs at a turn' 'pick.ts:2 if without braces' "$output"
expect 'nothing is written to the home directory' '^$' "$(ls -A "$empty_home")"
expect 'nothing is written into the project' '^$' "$(git -C "$provision_project" status --porcelain --untracked-files=all)"

mkdir -p "$pinned_tools/ruff/stale-package"
printf 'older\n' >"$pinned_tools/ruff/.pinned"
provision_run handoff >/dev/null
expect 'a bumped pin installs into a fresh folder' '^$' "$(ls -d "$pinned_tools/ruff/stale-package" 2>/dev/null || true)"
expect 'the fresh install is swapped in' 'ruff' "$(ls "$pinned_tools/ruff/bin" 2>/dev/null || true)"

phar_entry 0000000000000000000000000000000000000000000000000000000000000000
: >"$temporary_root/notices"
output="$(provision_run handoff env XDG_CACHE_HOME="$temporary_root/tampered-cache")"
expect 'a phar that does not match its SHA-256 is not installed' '^$' "$(ls "$temporary_root/tampered-cache/agents/linters/tools/phpstan" 2>/dev/null || true)"
expect 'a phar that does not match its SHA-256 is noted' 'phpstan could not be installed for PHP; regex rules only' "$(cat "$temporary_root/notices")"
expect_absent 'a phar that does not match its SHA-256 is never run' 'pick.php:3 ternary' "$output"
phar_entry "$(shasum -a 256 "$phpstan_phar" | cut -d ' ' -f 1)"

rm -f "$STUB_RECORD"/*-calls "$temporary_root/notices"
output="$(provision_run handoff env XDG_CACHE_HOME="$temporary_root/offline-cache" STUB_OFFLINE=1)"
expect 'offline, the regex rules run instead' 'pick.ts:4 else after an early exit' "$output"
expect 'offline, the failed install is noted' 'eslint could not be installed for JavaScript; regex rules only' "$(cat "$temporary_root/notices" 2>/dev/null)"
output="$(provision_run handoff env XDG_CACHE_HOME="$temporary_root/offline-cache" STUB_OFFLINE=1)"
expect 'a failed install is not retried at once' '^1$' "$(wc -l <"$STUB_RECORD/npm-calls" | tr -d ' ')"

mkdir -p "$temporary_root/path-bin"
cp "$pinned_tools/ruff/bin/ruff" "$temporary_root/path-bin/ruff"
rm -f "$STUB_RECORD"/*-calls
output="$(provision_run turn env XDG_CACHE_HOME="$temporary_root/path-cache" PATH="$temporary_root/path-bin:$stub_bin:$bare_bin:/usr/bin:/bin")"
expect 'a linter on PATH is used without installing' 'pick.py:2 else after an early exit' "$output"
expect_absent 'a linter on PATH needs no install' 'ruff' "$(cat "$STUB_RECORD/uv-calls" 2>/dev/null || true)"
rm "$user_registry/php.toml"

readonly other_project="$temporary_root/other"
new_project "$other_project"
mkdir -p "$other_project/src"
printf 'package main\n' >"$other_project/src/main.go"
printf 'echo ready\n' >"$other_project/src/run.sh"
printf '# Notes\n' >"$other_project/README.md"
printf '{"ready": true}\n' >"$other_project/src/data.json"
printf '#!/usr/bin/env bash\necho ready\n' >"$other_project/src/deploy"
chmod +x "$other_project/src/deploy"
readonly other_files=("$other_project/src/main.go" "$other_project/src/run.sh" "$other_project/README.md" "$other_project/src/data.json" "$other_project/src/deploy")
added_all "${other_files[@]}"
: >"$temporary_root/notices"
VERIFY_CHANGES_NOTICES="$temporary_root/notices" run_in "$other_project" turn "$style_check" "${other_files[@]}" >/dev/null
expect 'a language without a linter is noted' 'No linter for Go; regex rules only\.' "$(cat "$temporary_root/notices")"
expect 'the note says how to add the linter' 'ai-context linters add go -- <linter command>' "$(cat "$temporary_root/notices")"
expect 'each language is noted once per run' '^1$' "$(grep -c 'No linter for Shell' "$temporary_root/notices")"
expect_absent 'prose and data files are not noted' 'Markdown|JSON' "$(cat "$temporary_root/notices")"

readonly cli="$repository_root/bin/ai-context"
expect 'the CLI documents adding a linter' 'ai-context linters add <language>' "$("$cli" help)"
expect 'a bundled language is known to have an entry' 'PHP already has a registry entry' "$("$cli" linters add php 2>&1 || true)"
expect 'zsh files are not given to ShellCheck' "\['.sh', '.bash'\] \['sh', 'bash'\]" "$(python3 -c 'import sys, tomllib; shell = tomllib.load(open(sys.argv[1], "rb"))["shell"]; print(shell["extensions"], shell["shebangs"])' "$repository_root/resources/payload/.agents/linters/languages.toml")"
readonly quiet_bin="$temporary_root/quiet-bin"
mkdir -p "$quiet_bin"
printf '#!/usr/bin/env bash\nexit 0\n' >"$quiet_bin/shellcheck"
cat >"$stub_bin/shellcheck" <<'EOF'
#!/usr/bin/env bash
printf 'ran\n' >>"$STUB_RECORD/shellcheck-runs"
printf '%s:1:1: warning: Quote this to prevent word splitting. [SC2086]\n' "${!#}"
exit 1
EOF
chmod +x "$quiet_bin/shellcheck" "$stub_bin/shellcheck"
add_status=0
add_output="$(cd "$other_project" && PATH="$quiet_bin:$PATH" "$cli" linters add shell 2>&1)" || add_status=$?
expect 'a standard linter whose run reports nothing is not written' 'could not read' "$add_output"
expect 'an unverified standard linter exits non-zero' '^1$' "$add_status"
expect_absent 'an unverified standard linter writes no entry' 'shell\.toml' "$(ls "$user_registry" 2>/dev/null || true)"
add_output="$(cd "$other_project" && PATH="$stub_bin:$PATH" "$cli" linters add shell 2>&1 || true)"
expect 'adding a language writes a registry entry' 'agents/linters/shell.toml' "$add_output"
expect 'the scaffold is a valid entry from the standard linter' 'shellcheck pattern' "$(python3 -c 'import sys, tomllib; entry = tomllib.load(open(sys.argv[1], "rb")); print(entry["linter"]["name"], entry["linter"]["format"])' "$user_registry/shell.toml")"
expect 'adding a language twice keeps the first entry' 'already' "$("$cli" linters add shell 2>&1 || true)"
expect 'a language without a known linter is refused' 'No standard linter' "$("$cli" linters add klingon 2>&1 || true)"

readonly add_project="$temporary_root/add-go"
new_project "$add_project"
mkdir -p "$add_project/src"
printf 'package main\n\nfunc unused() {}\n' >"$add_project/src/main.go"
printf '# Notes\n' >"$add_project/README.md"
commit_fixtures "$add_project"
cat >"$stub_bin/gostub" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$STUB_RECORD/gostub-runs"
for file in "$@"; do
  [[ "$file" == *.go ]] && printf '%s:3:6: func unused is unused (unused)\n' "$file"
done
printf '1 issues:\n* unused: 1\n'
exit 1
EOF
cat >"$stub_bin/garbled" <<'EOF'
#!/usr/bin/env bash
printf 'something went sideways\n'
exit 1
EOF
chmod +x "$stub_bin/gostub" "$stub_bin/garbled"
expect 'a language without a verified linter asks for its command' 'linters add go -- ' "$("$cli" linters add go 2>&1 || true)"
add_status=0
add_output="$(cd "$add_project" && PATH="$stub_bin:$PATH" "$cli" linters add go -- garbled check 2>&1)" || add_status=$?
expect 'a linter whose output cannot be read is refused' 'could not read' "$add_output"
expect 'a refused linter exits non-zero' '^1$' "$add_status"
expect_absent 'a refused linter writes no entry' 'go\.toml' "$(ls "$user_registry")"
add_output="$(cd "$add_project" && PATH="$stub_bin:$PATH" "$cli" linters add go -- gostub run 2>&1 || true)"
expect 'a linter is run on the project'"'"'s files before its entry is written' 'run src/main\.go' "$(cat "$STUB_RECORD/gostub-runs" 2>/dev/null || true)"
expect 'a verified linter gets an entry' 'agents/linters/go\.toml' "$add_output"
expect 'the entry reads the format the linter printed' "gostub pattern \['run', '\{files\}'\] \[0, 1\]" "$(python3 -c 'import sys, tomllib; linter = tomllib.load(open(sys.argv[1], "rb"))["linter"]; print(linter["name"], linter["format"], linter["arguments"], linter["exit_codes"])' "$user_registry/go.toml" 2>&1)"
printf 'unused = "passthrough"\n' >>"$user_registry/go.toml"
added_all "$add_project/src/main.go"
output="$(PATH="$stub_bin:$PATH" run_in "$add_project" turn "$style_check" "$add_project/src/main.go")"
expect 'the written entry reports through the style check' 'src/main\.go:3 func unused is unused' "$output"
rm "$user_registry/go.toml"

rm -f "$STUB_RECORD/shellcheck-runs"
: >"$temporary_root/notices"
added_all "$other_project/src/run.sh"
PATH="$stub_bin:$PATH" VERIFY_CHANGES_NOTICES="$temporary_root/notices" run_in "$other_project" turn "$style_check" "$other_project/src/run.sh" >/dev/null
expect 'an added language runs its linter' 'ran' "$(cat "$STUB_RECORD/shellcheck-runs" 2>/dev/null || true)"
expect_absent 'an added language is no longer noted' 'Shell' "$(cat "$temporary_root/notices")"
rm -f "$user_registry/shell.toml"

readonly go_project="$temporary_root/go"
git init -q -b main "$go_project"
printf 'notes\n' >"$go_project/README.md"
commit_fixtures "$go_project"
git -C "$go_project" update-ref refs/remotes/origin/main HEAD
git -C "$go_project" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main
git -C "$go_project" switch -q -c add-go

write_go() {
  local event='{"session_id":"notices","tool_name":"Write","tool_use_id":"'"$1"'","cwd":"'"$go_project"'","tool_input":{"file_path":"'"$go_project/$1"'"}}'

  (cd "$go_project" && printf '%s' "$event" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" before-tool)
  printf 'package main\n' >"$go_project/$1"
  (cd "$go_project" && printf '%s' "$event" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" edit)
}

turn_go() {
  (cd "$go_project" && printf '{"session_id":"notices","cwd":"%s"}' "$go_project" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" turn)
}

first_notices="$(
  write_go first.go
  turn_go
)"
expect 'a language without a linter is noted to the user' '"systemMessage": "No linter for Go; regex rules only\. Add one with ai-context linters add go -- <linter command>\."' "$first_notices"
expect_absent 'the note does not block' '"decision"' "$first_notices"
expect 'the note is shown once' '^1$' "$(grep -o 'No linter for Go' <<<"$first_notices" | wc -l | tr -d ' ')"
second_notices="$(
  write_go second.go
  turn_go
)"
expect_absent 'the note is not repeated in the same session' 'No linter for Go' "$second_notices"

cat >"$user_registry/knot.toml" <<'EOF'
language = "Knot"
extensions = [".knot"]

[linter]
name = "knotlint"
format = "pattern"
pattern = '^(?P<path>[^:]+):(?P<line>\d+):\d+: (?P<message>.+) \[(?P<rule>\w+)\]$'
project = ["tools/knotlint"]
arguments = ["{files}"]

[rules]
KNOT1 = "else-after-exit"
EOF
readonly knot_project="$temporary_root/knot"
export KNOT_RECORD="$temporary_root/knot-runs"
git init -q -b main "$knot_project"
mkdir -p "$knot_project/tools"
cat >"$knot_project/tools/knotlint" <<'EOF'
#!/usr/bin/env bash
printf '%s %s %s\n' "${KNOT_ORIGIN:-check}" "${AGENTS_LINTERS_ACTIVE:-unmarked}" "$*" >>"$KNOT_RECORD"
for file in "$@"; do
  grep -n '^else' "$file" | while IFS=: read -r number _rest; do
    printf '%s:%s:1: else is redundant [KNOT1]\n' "$file" "$number"
  done
done
exit 1
EOF
chmod +x "$knot_project/tools/knotlint"
cat >"$knot_project/.git/hooks/pre-commit" <<'EOF'
#!/usr/bin/env bash
staged=$(git diff --cached --name-only -- '*.knot')
[[ -z "$staged" ]] || KNOT_ORIGIN=hook tools/knotlint $staged >/dev/null || true
for file in $staged; do
  sed -i.bak 's/[[:space:]]*$//' "$file" && rm -f "$file.bak"
  git add "$file"
done
EOF
chmod +x "$knot_project/.git/hooks/pre-commit"
commit_fixtures "$knot_project"
git -C "$knot_project" update-ref refs/remotes/origin/main HEAD
git -C "$knot_project" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main
git -C "$knot_project" switch -q -c add-knot

knot_event() {
  printf '{"session_id":"knots","tool_name":"Write","tool_use_id":"%s","cwd":"%s","tool_input":{"file_path":"%s/%s"}}' "$1" "$knot_project" "$knot_project" "$1"
}

write_knot() {
  (cd "$knot_project" && knot_event "$1" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" before-tool)
  printf '%b' "$2" >"$knot_project/$1"
  (cd "$knot_project" && knot_event "$1" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" edit)
}

turn_knot() {
  (cd "$knot_project" && printf '{"session_id":"knots","cwd":"%s"}' "$knot_project" | XDG_STATE_HOME="$temporary_root/state" sh "$hook" turn)
}

check_runs() {
  grep -c '^check ' "$KNOT_RECORD" 2>/dev/null || true
}

: >"$KNOT_RECORD"
first_turn="$(
  write_knot rope.knot 'start\nif ready  \n  stop\nelse\n  go\n'
  turn_knot
)"
expect 'the personal check reports a knot finding' 'rope.knot:4 else after an early exit' "$first_turn"
expect 'linters started by the check carry the re-entrancy marker' '^check 1 ' "$(cat "$KNOT_RECORD")"
runs_before_commit="$(check_runs)"
git -C "$knot_project" add rope.knot
git -C "$knot_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q -m rope
expect 'the project'"'"'s pre-commit hook ran the same linter' '^1$' "$(grep -c '^hook ' "$KNOT_RECORD")"
expect 'the hook rewrote the file it linted' '^if ready$' "$(sed -n 2p "$knot_project/rope.knot")"
after_commit="$(turn_knot)"
expect_absent 'a finding is reported once per file content, across the hook'"'"'s rewrite' 'rope.knot:4' "$after_commit"
expect 'the hook'"'"'s rewrite is checked once' "^$((runs_before_commit + 1))$" "$(check_runs)"
git -C "$knot_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q --allow-empty -m empty >/dev/null 2>&1
after_empty_commit="$(turn_knot)"
expect 'a commit alone does not re-run the linter on content it already checked' "^$((runs_before_commit + 1))$" "$(check_runs)"
expect_absent 'a commit alone reports nothing new' 'rope.knot' "$after_empty_commit"
expect 'the check never rewrites a file' '^start$' "$(sed -n 1p "$knot_project/rope.knot")"
cp -p "$knot_project/rope.knot" "$temporary_root/rope-reference"
touch "$knot_project/rope.knot"
turn_knot >/dev/null
expect 'a new modification time alone does not re-run the linter' "^$((runs_before_commit + 1))$" "$(check_runs)"
{
  printf 'begin\n'
  tail -n +2 "$temporary_root/rope-reference"
} >"$knot_project/rope.knot"
touch -r "$temporary_root/rope-reference" "$knot_project/rope.knot"
turn_knot >/dev/null
expect 'a same-size change under the old modification time is checked' "^$((runs_before_commit + 2))$" "$(check_runs)"

: >"$KNOT_RECORD"
nested="$(cd "$knot_project" && printf '{"session_id":"knots-nested","cwd":"%s"}' "$knot_project" | AGENTS_LINTERS_ACTIVE=1 XDG_STATE_HOME="$temporary_root/state" sh "$hook" turn)"
expect 'a hook started from the check does not start the check again' '^$' "$nested$(cat "$KNOT_RECORD")"

expect 'the project'"'"'s git hook is detected with the linter it runs' 'git-hooks: knotlint' "$(cd "$knot_project" && python3 -I -B "$linters" hooks)"

hook_fixture() {
  local name="$1" project="$temporary_root/runners/$1"

  new_project "$project"
  shift

  while (($# > 1)); do
    mkdir -p "$(dirname "$project/$1")"
    printf '%b' "$2" >"$project/$1"
    shift 2
  done

  printf '%s' "$project"
}

runner_project="$(hook_fixture hooks-path .githooks/pre-commit '#!/bin/sh\nruff check .\n')"
git -C "$runner_project" config core.hooksPath .githooks
expect 'core.hooksPath is detected' 'core-hooks-path: ruff' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
runner_project="$(hook_fixture husky .husky/pre-commit '#!/bin/sh\npnpm exec lint-staged\nvendor/bin/phpstan analyse\n' package.json '{"devDependencies":{"eslint":"9","ruff":"1"},"lint-staged":{"*.ts":["eslint --fix"]}}\n')"
expect 'husky is detected' 'husky: phpstan' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
expect 'lint-staged in package.json is detected' 'lint-staged: eslint' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
expect_absent 'dependencies are not mistaken for hooks' 'ruff' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
runner_project="$(hook_fixture lefthook lefthook.yml 'pre-commit:\n  commands:\n    lint:\n      run: npx eslint {staged_files}\n')"
expect 'lefthook is detected' 'lefthook: eslint' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
runner_project="$(hook_fixture pre-commit .pre-commit-config.yaml 'repos:\n  - repo: https://example.test/ruff-pre-commit\n    hooks:\n      - id: ruff\n')"
expect 'pre-commit is detected' 'pre-commit: ruff' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
runner_project="$(hook_fixture captainhook captainhook.json '{"pre-commit":{"actions":[{"action":"vendor/bin/phpstan analyse"}]}}\n')"
expect 'captainhook is detected' 'captainhook: phpstan' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
runner_project="$(hook_fixture grumphp grumphp.yml 'grumphp:\n  tasks:\n    phpstan: ~\n')"
expect 'grumphp is detected' 'grumphp: phpstan' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"
runner_project="$(hook_fixture none README.md 'notes\n')"
expect 'a project without hooks reports none' '^$' "$(cd "$runner_project" && python3 -I -B "$linters" hooks)"

for entry in "$repository_root"/resources/payload/.agents/linters/registry/*.toml; do
  expect_absent "$(basename "$entry") never asks its linter to fix files" '"--fix"|"fix"|--fix=' "$(grep -E '^(arguments|listing) ' "$entry")"
done
expect 'personal PHPStan helpers carry no type docblocks' '^$' "$(grep -rn -E '@(param|return)' "$repository_root/resources/payload/.agents/linters/phpstan" || true)"
rm "$user_registry/knot.toml"

if command -v uv >/dev/null 2>&1 || python3 -m pip --version >/dev/null 2>&1; then
  readonly python_project="$temporary_root/python"
  new_project "$python_project"
  printf '[tool.ruff]\nline-length = 10\n\n[tool.ruff.lint]\nselect = ["E501"]\n' >"$python_project/pyproject.toml"
  cat >"$python_project/report.py" <<'EOF'
def report(rows):
    if not rows:
        return ""
    else:
        rows.sort()

    for row in rows:
        if row:
            continue
        else:
            row.strip()

    if rows:
        raise ValueError("rows")
    elif len(rows):
        rows.pop()

    return rows


def clean(value):
    if value:
        value += 1
    else:
        value -= 1

    return value
EOF
  added_all "$python_project/report.py"
  output="$(lint_in "$python_project" handoff "$python_project/report.py")"

  if lint_failed "$output"; then
    skip 'Ruff could not be installed'
  else
    expect 'Ruff flags an else after a return' 'report.py:4 else after an early exit \(drop the else and dedent its body\): else:' "$output"
    expect 'Ruff flags an else after a continue' 'report.py:10 else after an early exit' "$output"
    expect 'Ruff flags an elif after a raise' 'report.py:15 else after an early exit' "$output"
    expect_absent 'an else after an assignment is silent' 'report.py:2[0-9] ' "$output"
    expect_absent 'the project'"'"'s Ruff settings are not used' 'E501|line too long' "$output"
    expect 'Ruff leaves no cache in the project' '^$' "$(untracked_outside_fixtures "$python_project" 'report.py|pyproject.toml')"
    expect 'Ruff keeps its cache under the cache home' 'ruff' "$(ls "$XDG_CACHE_HOME/agents/linters")"

    readonly layered_python="$temporary_root/layered-python"
    new_project "$layered_python"
    mkdir -p "$layered_python/generated"
    printf '[tool.ruff]\nextend-exclude = ["generated"]\n\n[tool.ruff.lint]\nselect = ["E501"]\nper-file-ignores = { "legacy.py" = ["RET505"] }\n' >"$layered_python/pyproject.toml"
    for name in kept.py legacy.py generated/out.py; do
      printf 'def pick(ready):\n    if ready:\n        return 1\n    else:\n        return 2\n' >"$layered_python/$name"
    done
    commit_fixtures "$layered_python"
    added_all "$layered_python/kept.py" "$layered_python/legacy.py" "$layered_python/generated/out.py"
    output="$(lint_in "$layered_python" turn "$layered_python/kept.py" "$layered_python/legacy.py" "$layered_python/generated/out.py")"
    expect 'Ruff layers the personal rules on the project configuration' 'kept.py:4 else after an early exit' "$output"
    expect_absent 'Ruff skips a path the project excludes' 'out.py:4 else' "$output"
    expect_absent 'Ruff keeps the project'"'"'s per-file ignores' 'legacy.py:4 else' "$output"
    output="$(run_in "$layered_python" turn "$style_check" "$layered_python/legacy.py" "$layered_python/generated/out.py")"
    expect_absent 'a per-file ignore is not reported by the regex rules either' 'legacy.py:4' "$output"
    expect 'a path the project excludes falls back to the regex rules' 'out.py:4 else after an early exit' "$output"
    expect 'the project is left untouched' '^$' "$(git -C "$layered_python" status --porcelain --untracked-files=all)"

    readonly ignoring_python="$temporary_root/ignoring-python"
    new_project "$ignoring_python"
    printf '[tool.ruff.lint]\nselect = ["RET"]\nignore = ["RET505"]\n' >"$ignoring_python/pyproject.toml"
    printf 'def pick(ready):\n    if ready:\n        return 1\n    else:\n        return 2\n' >"$ignoring_python/pick.py"
    commit_fixtures "$ignoring_python"
    added_all "$ignoring_python/pick.py"
    output="$(lint_in "$ignoring_python" turn "$ignoring_python/pick.py")"
    expect 'a personal Ruff code wins over the project ignoring it' 'pick.py:4 else after an early exit' "$output"
    sed 's/"--extend-select", "RET505,RET506,RET507,RET508", //' "$repository_root/resources/payload/.agents/linters/registry/python.toml" >"$user_registry/python.toml"
    output="$(lint_in "$ignoring_python" turn "$ignoring_python/pick.py")"
    rm "$user_registry/python.toml"
    expect_absent 'without the personal codes the project ignore holds' 'pick.py:4 else' "$output"
  fi
else
  skip 'Ruff needs uv or pip'
fi

if command -v npm >/dev/null 2>&1 && command -v node >/dev/null 2>&1; then
  readonly script_project="$temporary_root/scripts"
  new_project "$script_project"
  mkdir -p "$script_project/src" "$script_project/tests"
  printf '{"private":true}\n' >"$script_project/package.json"
  printf 'export default [{ rules: { semi: "error" } }];\n' >"$script_project/eslint.config.mjs"
  cat >"$script_project/src/price.ts" <<'EOF'
export function price(items: number[], express: boolean): number {
  let total = 0
  for (const item of items) {
    if (item > 0) {
      if (express) {
        if (item > 10) {
          while (total < item) {
            total += item * 37
          }
        }
      }
    }
  }
  return total
}
EOF
  cat >"$script_project/src/guard.ts" <<'EOF'
type Size = 5 | 7
enum Limit { Big = 40 }

export function pick(ready: boolean, items: { done: boolean; start(): void }[]): string {
  if (!ready) {
    return "later"
  } else if (ready) {
    throw new Error("now")
  }

  for (const item of items) {
    if (item.done) {
      continue
    } else {
      item.start()
    }
  }

  if (ready)
    return "now"

  const delay = 300
  const settings = { retries: 5000 }

  return [delay, settings.retries, 0, 1, 2].join()
}
EOF
  {
    printf 'export function build(): string[] {\n  const parts: string[] = []\n\n'
    for number in $(seq 1 60); do
      printf '  parts.push(`part %s`)\n' "$number"
    done
    printf '\n  return parts\n}\n\nexport const short = (): number => {\n  return 1\n}\n'
  } >"$script_project/src/build.ts"
  printf 'it("waits", () => {\n  expect(wait(1500)).toBe(true)\n})\n' >"$script_project/tests/wait.test.ts"
  cat >"$script_project/src/literals.ts" <<'EOF'
export function size(width: number, items: number[]): string {
  const label = width > 900 ? "large" : "small"
  let limit = 0
  limit = 40
  if (width > 600) {
    return items.map((item) => item * 3).join(label)
  }
  switch (width) {
    case 320:
      return [
        480, 640,
      ].join()
  }
  return items[7] > limit ? "wide" : label
}

export const scale = (factor: number): number => factor * 30

export function run(groups: number[][]): void {
  for (const group of groups) {
    if (group.length) {
      group.forEach((value) => {
        if (value) {
          if (value > group.length) {
            console.log(value)
          }
        }
      })
    }
  }
}

export const visible = (items: number[]): number[] =>
  items.filter((item) => item > 500)
EOF
  cat >"$script_project/src/Panel.vue" <<'EOF'
<script setup lang="ts">
setTimeout(refresh, 1500)
if (orders.length > 0) {
  load()
} else {
  wait()
}
</script>

<template>
  <OrderList :orders="orders" />
</template>
EOF
  cd "$script_project"
  added_all src/price.ts src/guard.ts src/build.ts tests/wait.test.ts src/Panel.vue src/literals.ts
  cd "$repository_root"
  output="$(lint_in "$script_project" handoff src/price.ts src/guard.ts src/build.ts tests/wait.test.ts src/Panel.vue src/literals.ts)"

  if lint_failed "$output"; then
    skip 'ESLint could not be installed with npm'
  else
    expect 'ESLint flags deep nesting without semicolons' 'price.ts:6 nested 4 control levels deep, more than 3' "$output"
    expect_absent 'ESLint reports nesting once' 'price.ts:7 nested' "$output"
    expect 'ESLint flags an unnamed literal' 'price.ts:8 unnamed literal 37' "$output"
    expect 'ESLint flags an else if after a return' 'guard.ts:7 else after an early exit' "$output"
    expect 'ESLint flags an else after a continue' 'guard.ts:14 else after an early exit' "$output"
    expect 'ESLint flags an if without braces across lines' 'guard.ts:19 if without braces' "$output"
    expect_absent 'named literals, types and enums are silent' 'guard.ts:(1|2|22|23|25) ' "$output"
    expect 'ESLint flags a long function at its header' 'build.ts:1 function of 66 lines, more than 50 \(split it into named steps\)' "$output"
    expect_absent 'a short function is silent' 'build.ts:6[89] ' "$output"
    expect_absent 'a literal in a test is silent' 'wait.test.ts' "$output"
    expect 'ESLint checks a Vue script' 'Panel.vue:2 unnamed literal 1500' "$output"
    expect 'ESLint flags a literal in a condition' 'literals.ts:5 unnamed literal 600' "$output"
    expect 'ESLint flags a literal in a callback' 'literals.ts:6 unnamed literal 3' "$output"
    expect 'ESLint flags a literal index' 'literals.ts:14 unnamed literal 7' "$output"
    expect_absent 'constants, assignments, cases, data rows and arrow results are named' 'literals.ts:(2|4|9|11|17) ' "$output"
    expect 'ESLint counts nesting through a callback' 'literals.ts:24 nested 4 control levels deep' "$output"
    expect 'only the first line of a constant is named' 'literals.ts:34 unnamed literal 500' "$output"
    expect_absent 'an else after a plain branch is silent in Vue' 'Panel.vue:5 ' "$output"
    expect_absent 'the project'"'"'s ESLint settings are not used' 'semi|Missing semicolon' "$output"
    expect 'ESLint leaves nothing in the project' '^$' "$(untracked_outside_fixtures "$script_project" 'src/|tests/|package.json|eslint.config.mjs')"

    added_lines src/build.ts 30
    output="$(lint_in "$script_project" turn src/build.ts)"
    expect_absent 'one added line in an already long function is silent' 'function of' "$output"

    added_lines src/guard.ts 7
    output="$(lint_in "$script_project" edit src/guard.ts)"
    expect 'a linter measured within the budget runs on an edit' 'guard.ts:7 else after an early exit' "$output"

    readonly pinned_stamp="$XDG_CACHE_HOME/agents/linters/tools/eslint/.pinned"
    cp "$pinned_stamp" "$temporary_root/pinned-stamp"
    printf 'older\n' >"$pinned_stamp"
    output="$(lint_in "$script_project" edit src/guard.ts)"
    expect 'a pinned linter that needs installing waits for the turn' '^$' "$output"
    expect 'the install is left to the turn' '^older$' "$(cat "$pinned_stamp")"
    cp "$temporary_root/pinned-stamp" "$pinned_stamp"

    readonly layered_scripts="$temporary_root/layered-scripts"
    new_project "$layered_scripts"
    mkdir -p "$layered_scripts/src/generated"
    printf '{"private":true}\n' >"$layered_scripts/package.json"
    cat >"$layered_scripts/eslint.config.mjs" <<'EOF'
const local = {
  rules: {
    shout: {
      create: (context) => ({
        Literal(node) {
          if (node.value === "LOUD") context.report({ node, message: "too loud" })
        },
      }),
    },
  },
}

export default [
  { ignores: ["src/generated/**"] },
  { plugins: { local }, rules: { semi: "error", "local/shout": "error", "max-lines-per-function": ["error", 200] } },
]
EOF
    printf 'export function pick(ready: boolean): string {\n  if (ready) {\n    return "now"\n  } else {\n    return "LOUD" // eslint-disable-line local/shout\n  }\n}\n' >"$layered_scripts/src/kept.ts"
    cp "$layered_scripts/src/kept.ts" "$layered_scripts/src/generated/out.ts"
    cp "$script_project/src/build.ts" "$layered_scripts/src/build.ts"
    commit_fixtures "$layered_scripts"
    cd "$layered_scripts"
    added_all src/kept.ts src/generated/out.ts src/build.ts
    cd "$repository_root"
    output="$(lint_in "$layered_scripts" turn src/kept.ts src/generated/out.ts src/build.ts)"
    expect 'ESLint layers the personal rules on the project configuration' 'kept.ts:4 else after an early exit' "$output"
    expect_absent 'ESLint skips a path the project ignores' 'out.ts:4 else' "$output"
    expect_absent 'the project'"'"'s own rules are not reported' 'semi|too loud|shout' "$output"
    expect 'a personal rule the project also sets keeps the personal setting' 'build.ts:1 function of 66 lines, more than 50' "$output"
    expect 'the layered configuration is kept in the cache' 'eslint.config.mjs' "$(find "$XDG_CACHE_HOME/agents/linters/eslint" -name 'eslint.config.*' 2>/dev/null || true)"
    expect 'the project is left untouched' '^$' "$(git -C "$layered_scripts" status --porcelain --untracked-files=all)"

    mkdir -p "$user_registry/eslint"
    cat >"$user_registry/eslint/eslint.config.mjs" <<'EOF'
const shout = {
  create: (context) => ({
    Literal(node) {
      if (node.value === "QUIET") context.report({ node, message: "Quiet literal." })
    },
  }),
}

export default [{ plugins: { private: { rules: { shout } } }, rules: { "private/shout": "error" } }]
EOF
    for project in "$script_project" "$layered_scripts"; do
      printf 'export const level = (): string => "QUIET"\n' >"$project/src/quiet.ts"
      cd "$project"
      added_all src/quiet.ts
      cd "$repository_root"
      output="$(lint_in "$project" turn src/quiet.ts)"
      expect "a private ESLint rule is loaded from the private directory in $(basename "$project")" 'quiet.ts:1 Quiet literal\.' "$output"
    done
    cd "$layered_scripts"
    added_all src/kept.ts
    cd "$repository_root"
    output="$(lint_in "$layered_scripts" turn src/kept.ts)"
    expect_absent 'a private ESLint rule passes clean code' 'Quiet' "$output"

    readonly outer_scripts="$temporary_root/outer-scripts"
    readonly monorepo="$outer_scripts/monorepo"
    mkdir -p "$outer_scripts"
    printf 'throw new Error("a configuration above the repository was loaded")\n' >"$outer_scripts/eslint.config.mjs"
    new_project "$monorepo"
    mkdir -p "$monorepo/packages/a/src/legacy" "$monorepo/packages/b/src" "$monorepo/packages/b/generated"
    printf '{"private":true}\n' | tee "$monorepo/package.json" "$monorepo/packages/a/package.json" >"$monorepo/packages/b/package.json"
    printf 'export default [{ ignores: ["packages/b/generated/**"] }]\n' >"$monorepo/eslint.config.mjs"
    printf 'export default [{ ignores: ["src/legacy/**"] }, { files: ["src/**"], rules: { semi: "error" } }]\n' >"$monorepo/packages/a/eslint.config.mjs"
    monorepo_files=(packages/a/src/new.ts packages/a/src/legacy/old.ts packages/b/src/kept.ts packages/b/generated/made.ts)
    for file in "${monorepo_files[@]}"; do
      printf 'export const level = (): string => "QUIET"\n' >"$monorepo/$file"
    done
    commit_fixtures "$monorepo"
    cd "$monorepo"
    added_all "${monorepo_files[@]}"
    cd "$repository_root"
    output="$(lint_in "$monorepo" turn "${monorepo_files[@]}")"
    expect 'a package configuration runs ESLint on its files' 'packages/a/src/new\.ts:1 Quiet literal\.' "$output"
    expect_absent 'a package configuration applies its patterns from its own folder' 'legacy/old\.ts:1 Quiet' "$output"
    expect 'a package without a configuration uses the nearest one above' 'packages/b/src/kept\.ts:1 Quiet literal\.' "$output"
    expect_absent 'the nearest configuration above applies its patterns from its own folder' 'generated/made\.ts:1 Quiet' "$output"
    expect 'two configurations get two layered configurations' '^2$' "$(find "$XDG_CACHE_HOME/agents/linters/eslint" -name 'eslint.config.*' -newer "$monorepo/eslint.config.mjs" | wc -l | tr -d ' ')"
    readonly plain_scripts="$outer_scripts/plain"
    new_project "$plain_scripts"
    mkdir -p "$plain_scripts/src"
    printf '{"private":true}\n' >"$plain_scripts/package.json"
    printf 'export const level = (): string => "QUIET"\n' >"$plain_scripts/src/plain.ts"
    commit_fixtures "$plain_scripts"
    cd "$plain_scripts"
    added_all src/plain.ts
    cd "$repository_root"
    output="$(lint_in "$plain_scripts" turn src/plain.ts)"
    expect 'a configuration above the repository is not loaded' 'src/plain\.ts:1 Quiet literal\.' "$output"
    rm -r "$user_registry/eslint" "$script_project/src/quiet.ts" "$layered_scripts/src/quiet.ts"
  fi
else
  skip 'ESLint needs node and npm'
fi

if command -v composer >/dev/null 2>&1 && command -v php >/dev/null 2>&1; then
  readonly php_project="$temporary_root/php"
  new_project "$php_project"
  mkdir -p "$php_project/app" "$php_project/stubs" "$php_project/tests"
  printf '{"autoload":{"classmap":["app/","stubs/"]},"require-dev":{"phpstan/phpstan":"2.1.54"}}\n' >"$php_project/composer.json"
  printf 'vendor/\n' >"$php_project/.gitignore"
  printf 'parameters:\n    level: 6\n    paths:\n        - app\n    excludePaths:\n        - app/Excluded.php\n' >"$php_project/phpstan.neon"
  printf '<?php\n\ndeclare(strict_types=1);\n\n$label = $ready ? "paid" : "open";\n' >"$php_project/app/Excluded.php"
  printf '<?php\n\nnamespace Illuminate\\Database\\Eloquent;\n\nabstract class Model\n{\n}\n' >"$php_project/stubs/Model.php"
  cat >"$php_project/app/Orders.php" <<'EOF'
<?php

declare(strict_types=1);

namespace App;

use Illuminate\Database\Eloquent\Model;

final class Invoice extends Model
{
}

class Orders
{
    public function status(bool $paid): string
    {
        if ($paid) {
            return 'paid';
        } else {
            return 'open';
        }
    }

    public function deep(array $orders): void
    {
        foreach ($orders as $order) {
            if ($order) {
                foreach ($order as $line) {
                    if ($line) {
                        while ($line) {
                            $line = null;
                        }
                    }
                }
            }
        }
    }

    public function wait(): int
    {
        sleep(3600);
        $timeoutSeconds = 30;
        $this->retry(times: 5);

        return $timeoutSeconds;
    }

    public function search(array $ids, int $id): bool
    {
        return in_array(
            $id,
            $ids,
        );
    }

    public function decode(string $json): array
    {
        return json_decode($json, true);
    }

    public function label(bool $paid, string $name): string
    {
        $prefix = $paid ? 'paid' : 'open';

        return 'Order '
            . $name . $prefix;
    }

    public function many(int $value): int
    {
        if ($value === 1) {
            return 1;
        }

        if ($value === 2) {
            return 2;
        }

        if ($value > 0) {
            return $value;
        }

        return 0;
    }

    public function retry(int $times): void
    {
    }
}
EOF
  {
    printf '<?php\n\ndeclare(strict_types=1);\n\nnamespace App;\n\nfunction build(): array\n{\n    $parts = [];\n\n'
    for number in $(seq 1 55); do
      printf '    $parts[] = "part %s";\n' "$number"
    done
    printf '\n    return $parts;\n}\n'
  } >"$php_project/app/build.php"
  cat >"$php_project/app/Clean.php" <<'EOF'
<?php

declare(strict_types=1);

namespace App;

use Illuminate\Database\Eloquent\Model;

class Account extends Model
{
    public const LIMIT = 50;

    public function find(array $ids, int $id, string $json): mixed
    {
        if (! in_array($id, $ids, strict: true)) {
            return json_decode($json, flags: JSON_THROW_ON_ERROR);
        }

        $names = ['first' => 10, 'second' => 20];

        return match ($id) {
            404 => "missing {$id}",
            default => $names[$id] ?? self::LIMIT,
        };
    }
}
EOF
  printf '<?php\n\nit("waits", function () {\n    sleep(3600);\n});\n' >"$php_project/tests/WaitTest.php"
  cat >"$php_project/app/Labels.php" <<'EOF'
<?php

declare(strict_types=1);

namespace App;

trait Labels
{
    public function label(bool $paid): string
    {
        return $paid ? 'paid' : 'open';
    }
}
EOF
  cat >"$php_project/app/Dates.php" <<'EOF'
<?php

declare(strict_types=1);

namespace App;

final class Dates
{
    public function range(\DateTimeImmutable $start, \DateTimeImmutable $end): string
    {
        return $start->format('j M').' - '.$end->format('j M');
    }
}
EOF

  if (cd "$php_project" && composer install -q --no-interaction >/dev/null 2>&1); then
    cd "$php_project"
    added_all app/Orders.php app/build.php app/Clean.php tests/WaitTest.php app/Dates.php
    cd "$repository_root"
    commit_fixtures "$php_project"
    output="$(lint_in "$php_project" turn app/Orders.php app/build.php app/Clean.php tests/WaitTest.php app/Dates.php)"
    expect 'PHPStan flags concatenation with a method result' 'Dates.php:11 concatenation \(interpolate\)' "$output"
    expect 'PHPStan flags a final model through its parents' 'Orders.php:9 final on an Eloquent model \(models stay extendable\)' "$output"
    expect 'PHPStan flags an else after a return' 'Orders.php:19 else after an early exit' "$output"
    expect 'PHPStan flags deep nesting once' 'Orders.php:29 nested 4 control levels deep, more than 3' "$output"
    expect_absent 'PHPStan reports nesting once' 'Orders.php:30 ' "$output"
    expect 'PHPStan flags an unnamed literal' 'Orders.php:41 unnamed literal 3600' "$output"
    expect_absent 'named literals are silent' 'Orders.php:4[23] ' "$output"
    expect 'PHPStan flags a loose search across lines' 'Orders.php:50 in_array without strict: true' "$output"
    expect 'PHPStan flags json without the throw flag' 'Orders.php:58 json_decode without JSON_THROW_ON_ERROR' "$output"
    expect 'PHPStan flags a ternary' 'Orders.php:63 ternary \(use \?\?, match or a guard\)' "$output"
    expect 'PHPStan flags concatenation across lines' 'Orders.php:65 concatenation \(interpolate\)' "$output"
    expect 'PHPStan flags too many returns' 'Orders.php:69 function with 4 returns, more than 3' "$output"
    expect 'PHPStan flags a long function' 'build.php:7 function of 62 lines, more than 50' "$output"
    expect_absent 'clean PHP is silent' 'Clean.php' "$output"
    expect_absent 'a literal in a test is silent' 'WaitTest.php' "$output"
    expect 'PHPStan leaves nothing in the project' '^$' "$(git -C "$php_project" status --porcelain --untracked-files=all)"

    added_all "$php_project/app/Excluded.php" "$php_project/app/Clean.php"
    output="$(run_in "$php_project" turn "$style_check" "$php_project/app/Excluded.php" "$php_project/app/Clean.php")"
    expect 'a file the project excludes from PHPStan falls back to the regex rules' 'Excluded.php:5 ternary' "$output"

    added_all "$php_project/app/Labels.php"
    output="$(run_in "$php_project" turn "$style_check" "$php_project/app/Labels.php")"
    expect 'an unused trait is still checked' 'Labels.php:11 ternary' "$output"

    mkdir -p "$user_registry/phpstan/rules"
    cat >"$user_registry/phpstan/rules/ShoutRule.php" <<'EOF'
<?php

declare(strict_types=1);

namespace PrivateFixture\Rules;

use PhpParser\Node;
use PhpParser\Node\Scalar\String_;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<String_>
 */
final class ShoutRule implements Rule
{
    public function getNodeType(): string
    {
        return String_::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        if ($node->value !== 'LOUD') {
            return [];
        }

        return [RuleErrorBuilder::message('Loud literal.')->identifier('private.shout')->build()];
    }
}
EOF
    printf "<?php\n\nfunction volume(): string\n{\n    return 'LOUD';\n}\n" >"$php_project/app/Loud.php"
    added_all "$php_project/app/Loud.php" "$php_project/app/Clean.php"
    output="$(lint_in "$php_project" turn "$php_project/app/Loud.php" "$php_project/app/Clean.php")"
    expect 'a private PHPStan rule is loaded from the private directory' 'Loud.php:5 Loud literal\.' "$output"
    expect_absent 'a private PHPStan rule passes clean code' 'Clean.php' "$output"
    rm -r "$user_registry/phpstan" "$php_project/app/Loud.php"
  else
    cd "$repository_root"
    skip 'PHPStan could not be installed with composer'
  fi
else
  skip 'PHPStan needs php and composer'
fi

if command -v cargo >/dev/null 2>&1 && cargo clippy --version >/dev/null 2>&1; then
  readonly rust_project="$temporary_root/rust"
  new_project "$rust_project"
  mkdir -p "$rust_project/src"
  printf '[package]\nname = "fixture"\nversion = "0.1.0"\nedition = "2021"\n' >"$rust_project/Cargo.toml"
  cat >"$rust_project/src/lib.rs" <<'EOF'
pub fn size(values: &[u32]) -> u32 {
    if values.is_empty() {
        return 0;
    } else {
        println!("{}", values.len());
    }
    values.iter().sum()
}

pub fn walk(values: &[u32]) -> u32 {
    let mut total = 0;
    for value in values {
        if *value > 0 {
            if *value > 1 {
                if *value > 2 {
                    if *value > 3 {
                        total += 1;
                    }
                }
            }
        }
    }
    total
}

pub fn clean(values: &[u32]) -> u32 {
    let total: u32 = values.iter().sum();

    total
}
EOF
  {
    printf 'pub fn build() -> Vec<u32> {\n    let mut parts = Vec::new();\n'
    for number in $(seq 1 55); do
      printf '    parts.push(%s);\n' "$number"
    done
    printf '    parts\n}\n'
  } >"$rust_project/src/build.rs"
  printf 'mod build;\n' >>"$rust_project/src/lib.rs"
  cat >>"$rust_project/src/lib.rs" <<'EOF'

pub struct Walker;

impl Walker {
    pub fn walk(&self, values: &[u32]) -> u32 {
        let mut total = 0;
        for value in values {
            if *value > 0 {
                if *value > 1 {
                    total += 1;
                }
            }
        }
        total
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn walks() {
        for value in [1u32] {
            if value > 0 {
                if value > 1 {
                    assert!(value > 1);
                }
            }
        }
    }
}
EOF
  printf 'pub fn orphan(ready: bool) -> u32 {\n    if ready {\n        return 1;\n    } else {\n        println!("later");\n    }\n    0\n}\n' >"$rust_project/src/orphan.rs"
  (cd "$rust_project" && cargo generate-lockfile -q)
  commit_fixtures "$rust_project"
  added_all "$rust_project/src/lib.rs" "$rust_project/src/build.rs"
  output="$(lint_in "$rust_project" turn "$rust_project/src/lib.rs" "$rust_project/src/build.rs")"

  if lint_failed "$output"; then
    skip 'Clippy did not run'
  else
    expect 'Clippy flags an else after a return' 'lib.rs:4 else after an early exit' "$output"
    expect 'Clippy flags a long function' 'build.rs:1 function of [0-9]+ lines, more than 50' "$output"
    expect_absent 'clean Rust is silent' 'lib.rs:(2[5-9]|30) ' "$output"
    expect_absent 'nesting is left to the regex rules, which count from the function' 'nested' "$output"

    output="$(run_in "$rust_project" turn "$style_check" "$rust_project/src/lib.rs")"
    expect 'deep nesting in Rust is reported by the regex rules' 'lib.rs:15 nested 4 control levels deep' "$output"
    expect_absent 'three levels inside a method or a test module are silent' 'lib.rs:(3[7-9]|[4-6][0-9]) nested' "$output"
    expect 'Clippy leaves nothing in the project' '^$' "$(git -C "$rust_project" status --porcelain --untracked-files=all)"

    added_all "$rust_project/src/orphan.rs"
    output="$(run_in "$rust_project" turn "$style_check" "$rust_project/src/orphan.rs")"
    expect 'a file outside the crate falls back to the regex rules' 'orphan.rs:4 else after an early exit' "$output"

    {
      printf 'pub fn spaced() -> Vec<u32> {\n    let mut parts = Vec::new();\n'
      for number in $(seq 1 48); do
        printf '    parts.push(%s);\n' "$number"
      done
      for number in $(seq 1 20); do
        printf '    // step %s\n\n' "$number"
      done
      printf '    parts.push(99);\n    parts\n}\n'
    } >"$rust_project/src/spaced.rs"
    printf 'mod spaced;\n' >>"$rust_project/src/lib.rs"
    added_lines "$rust_project/src/spaced.rs" 91
    output="$(lint_in "$rust_project" turn "$rust_project/src/spaced.rs")"
    expect 'a line added past Clippy'"'"'s code-line count still grows the function' 'spaced.rs:1 function of 51 lines, more than 50' "$output"

    printf 'too-many-lines-threshold = 200\ndisallowed-names = ["toto"]\n' >"$rust_project/clippy.toml"
    commit_fixtures "$rust_project"
    added_all "$rust_project/src/lib.rs" "$rust_project/src/build.rs"
    output="$(lint_in "$rust_project" turn "$rust_project/src/lib.rs" "$rust_project/src/build.rs")"
    expect 'Clippy still runs with a project clippy.toml' 'lib.rs:4 else after an early exit' "$output"
    expect 'a personal threshold the project also sets keeps the personal value' 'build.rs:1 function of [0-9]+ lines, more than 50' "$output"
    layered_clippy="$(find "$XDG_CACHE_HOME/agents/linters/clippy" -name clippy.toml 2>/dev/null || true)"
    expect 'the project'"'"'s Clippy settings are kept' 'disallowed-names = \["toto"\]' "$(cat "$layered_clippy" 2>/dev/null)"
    expect 'the personal Clippy settings are layered on top' 'too-many-lines-threshold = 50' "$(cat "$layered_clippy" 2>/dev/null)"
    expect 'Clippy leaves the project untouched' '^$' "$(git -C "$rust_project" status --porcelain --untracked-files=all)"
  fi
else
  skip 'Clippy needs cargo'
fi

readonly slow_bin="$temporary_root/slow-bin"
mkdir -p "$slow_bin"
cat >"$slow_bin/sleepy" <<'EOF'
#!/usr/bin/env bash
case "$1" in
  --version)
    sleep "${SLEEPY_VERSION:-0}"
    printf 'sleepy 1.0\n'
    exit 0
    ;;
  --list)
    sleep "${SLEEPY_LISTING:-0}"
    shift
    printf '%s\n' "$@"
    exit 0
    ;;
esac
printf 'ran\n' >>"$STUB_RECORD/sleepy-runs"
if [[ -n "${SLEEPY_CHILD:-}" ]]; then
  sleep 30 &
  printf '%s %s\n' "$$" "$!" >"$SLEEPY_CHILD"
fi
sleep "${SLEEPY_SECONDS:-0}"
printf '%s:1:1: loud thing [sleepy/loud]\n' "$1"
exit 1
EOF
chmod +x "$slow_bin/sleepy"

sleepy_entry() {
  cat >"$user_registry/sleepy.toml" <<EOF
language = "Sleepy"
extensions = [".zz"]

[linter]
name = "sleepy"
format = "pattern"
pattern = '^(?P<path>[^:]+):(?P<line>\\d+):\\d+: (?P<message>.+) \\[(?P<rule>[\\w/]+)\\]\$'
path = "sleepy"
arguments = ["{files}"]
passthrough = ["sleepy/"]
$1
EOF
}

sleepy_project() {
  new_project "$temporary_root/$1"
  printf 'loud\n' >"$temporary_root/$1/a.zz"
  (cd "$temporary_root/$1" && added_all a.zz)
}

sleepy_lint() {
  local project="$1" phase="$2"

  PATH="$slow_bin:$PATH" lint_in "$temporary_root/$project" "$phase" a.zz
}

sleepy_entry ''
sleepy_project sleepy-edit
rm -f "$STUB_RECORD/sleepy-runs"
output="$(SLEEPY_SECONDS=4 SLEEPY_CHILD="$temporary_root/sleepy-child" sleepy_lint sleepy-edit edit)"
expect 'a linter over the edit budget waits for the turn' '^$' "$output"
child_pid="$(cut -d ' ' -f 2 "$temporary_root/sleepy-child" 2>/dev/null || true)"
child_state="$(kill -0 "$child_pid" 2>/dev/null && printf 'alive' || printf 'gone')"
expect 'a timed-out linter takes its child processes with it' '^gone$' "$child_state"
[[ "$child_state" == gone ]] || kill "$child_pid"
rm -f "$STUB_RECORD/sleepy-runs"
output="$(SLEEPY_SECONDS=4 sleepy_lint sleepy-edit edit)"
expect 'a linter that timed out at the edit budget is not started on the next edit' '^$' "$(cat "$STUB_RECORD/sleepy-runs" 2>/dev/null || true)"

sleepy_project sleepy-turn
rm -f "$STUB_RECORD/sleepy-runs"
: >"$temporary_root/notices"
started_at="$(date +%s)"
output="$(SLEEPY_SECONDS=8 VERIFY_CHANGES_NOTICES="$temporary_root/notices" sleepy_lint sleepy-turn turn)"
expect 'a linter over the turn budget is stopped at five seconds' '^[5-7]$' "$(($(date +%s) - started_at))"
expect 'a linter over the turn budget waits for the handoff check' 'sleepy is over the 5 s turn budget; its rules wait for the handoff check' "$(cat "$temporary_root/notices")"
expect_absent 'a linter over the turn budget reports nothing at the turn' 'loud thing' "$output"
rm -f "$STUB_RECORD/sleepy-runs"
output="$(SLEEPY_SECONDS=8 sleepy_lint sleepy-turn turn)"
expect 'a linter over the turn budget is not started at the next turn' '^$' "$(cat "$STUB_RECORD/sleepy-runs" 2>/dev/null || true)"
output="$(sleepy_lint sleepy-turn handoff)"
expect 'the handoff check runs the deferred linter' 'a\.zz:1 loud thing' "$output"
output="$(sleepy_lint sleepy-turn turn)"
expect 'a linter measured within the turn budget at the handoff runs at the next turn' 'a\.zz:1 loud thing' "$output"

sleepy_entry 'listing = ["--list", "{files}"]'
sleepy_project sleepy-listing
output="$(SLEEPY_SECONDS=1.3 SLEEPY_LISTING=1.3 sleepy_lint sleepy-listing edit)"
expect 'the listing shares the run'"'"'s edit budget' '^$' "$output"

sleepy_entry 'version = { arguments = ["--version"], minimum = 1 }'
sleepy_project sleepy-version
output="$(SLEEPY_SECONDS=1.3 SLEEPY_VERSION=1.3 sleepy_lint sleepy-version edit)"
expect 'the version probe shares the run'"'"'s edit budget' '^$' "$output"

sleepy_entry ''
sleepy_survivors() {
  local pid pids=() survivors=""

  read -r -a pids <"$temporary_root/sleepy-signal-pids" || true

  for pid in "${pids[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then
      survivors+="$pid "
      kill -KILL "$pid" 2>/dev/null || true
    fi
  done

  printf '%s' "$survivors"
}

wait_for_sleepy() {
  for _ in $(seq 1 50); do
    [[ -s "$temporary_root/sleepy-signal-pids" ]] && return
    sleep 0.1
  done
}

readonly signal_project="$temporary_root/sleepy-signal"
new_project "$signal_project"
printf 'quiet\n' >"$signal_project/notes.txt"
commit_fixtures "$signal_project"
printf '{"session_id":"signal","tool_name":"Write","tool_use_id":"a","cwd":"%s","tool_input":{"file_path":"%s/a.zz"}}' "$signal_project" "$signal_project" >"$temporary_root/signal-write.json"
(cd "$signal_project" && PATH="$slow_bin:$PATH" XDG_STATE_HOME="$temporary_root/state" sh "$hook" before-tool <"$temporary_root/signal-write.json") >/dev/null
printf 'loud\n' >"$signal_project/a.zz"
(cd "$signal_project" && PATH="$slow_bin:$PATH" XDG_STATE_HOME="$temporary_root/state" sh "$hook" edit <"$temporary_root/signal-write.json") >/dev/null
printf '{"session_id":"signal","cwd":"%s"}' "$signal_project" >"$temporary_root/signal-turn.json"
rm -f "$temporary_root/sleepy-signal-pids"
(cd "$signal_project" && PATH="$slow_bin:$PATH" SLEEPY_SECONDS=30 SLEEPY_CHILD="$temporary_root/sleepy-signal-pids" XDG_STATE_HOME="$temporary_root/state" \
  exec sh "$hook" turn <"$temporary_root/signal-turn.json" >/dev/null) &
hook_pid=$!
wait_for_sleepy
expect 'the turn hook started the linter' '[0-9]' "$(cat "$temporary_root/sleepy-signal-pids" 2>/dev/null || true)"
kill -TERM "$hook_pid"
wait "$hook_pid" 2>/dev/null || true
sleep 1
expect 'a linter and its children stop when the hook is terminated' '^$' "$(sleepy_survivors)"

rm -f "$temporary_root/sleepy-signal-pids"
(cd "$signal_project" && PATH="$slow_bin:$PATH" SLEEPY_SECONDS=30 SLEEPY_CHILD="$temporary_root/sleepy-signal-pids" ADDED_LINES="$temporary_root/added" VERIFY_CHANGES_PHASE=handoff \
  exec python3 -I -B "$style_check" a.zz >/dev/null) &
check_pid=$!
wait_for_sleepy
expect 'the style check started the linter' '[0-9]' "$(cat "$temporary_root/sleepy-signal-pids" 2>/dev/null || true)"
kill -TERM "$check_pid"
wait "$check_pid" 2>/dev/null || true
sleep 1
expect 'a linter and its children stop when the style check is terminated' '^$' "$(sleepy_survivors)"
rm "$user_registry/sleepy.toml"

readonly span_bin="$temporary_root/span-bin"
mkdir -p "$span_bin"
printf '#!/usr/bin/env bash\nprintf "%%s:1:1: function has %%s lines [span/long]\\n" "$1" "$SPAN_LENGTH"\nexit 1\n' >"$span_bin/spanlint"
chmod +x "$span_bin/spanlint"
cat >"$user_registry/span.toml" <<'EOF'
language = "Span"
extensions = [".span"]

[linter]
name = "spanlint"
span = "source"
format = "pattern"
pattern = '^(?P<path>[^:]+):(?P<line>\d+):\d+: (?P<message>.+) \[(?P<rule>[\w/]+)\]$'
path = "spanlint"
arguments = ["{files}"]

[rules]
"span/long" = "function-length"

[patterns]
length = 'has (\d+) lines'
EOF
readonly span_project="$temporary_root/span"
new_project "$span_project"

span_lint() {
  (cd "$span_project" && PATH="$span_bin:$PATH" SPAN_LENGTH="$1" lint_in "$span_project" handoff "$2")
}

{
  printf 'fn long() {\n    /* a stray } here,\n       and } here */\n'
  for number in $(seq 1 49); do
    printf '    step(%s);\n' "$number"
  done
  printf '    done();\n}\n'
} >"$span_project/comment.span"
added_lines comment.span 52
expect 'braces in a block comment do not end the function' 'comment.span:1 function of 51 lines' "$(span_lint 51 comment.span)"

{
  printf 'fn long() {\n    let close = '"'"'}'"'"';\n'
  for number in $(seq 1 49); do
    printf '    step(%s);\n' "$number"
  done
  printf '    done();\n}\n'
} >"$span_project/char.span"
added_lines char.span 51
expect 'a brace in a char literal does not end the function' 'char.span:1 function of 51 lines' "$(span_lint 51 char.span)"

{
  printf 'fn long() {\n'
  for number in $(seq 1 60); do
    printf '    step(%s);\n' "$number"
  done
  for number in $(seq 1 10); do
    printf '    // note %s\n\n' "$number"
  done
  printf '    done();\n}\n'
} >"$span_project/notes.span"
added_lines notes.span {62..82}
expect_absent 'added comments and blank lines do not count as growth of a code-only length' 'notes.span:1 function of' "$(span_lint 61 notes.span)"
added_lines notes.span 50
expect 'an added code line in a long-enough function still counts' 'notes.span:1 function of 51 lines' "$(span_lint 51 notes.span)"
rm "$user_registry/span.toml"

if ((failures > 0)); then
  exit 1
fi

printf 'linters tests passed'
((${#skipped[@]} == 0)) || printf ' (%s skipped)' "${#skipped[@]}"
printf '\n'
