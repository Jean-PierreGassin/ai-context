#!/usr/bin/env bash
# shellcheck disable=SC2016 # replies hold literal Markdown backticks
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-evidence-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/verify-changes.sh"
readonly project="$temporary_root/shop"
readonly scratch="$temporary_root/scratch"
readonly transcripts="$temporary_root/transcripts"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"
export AGENTS_LINTERS=off

mkdir -p "$XDG_CONFIG_HOME/agents" "$transcripts" "$scratch" "$project/screens" "$project/src/components" "$project/app" "$project/tests" "$project/docs" "$project/config" "$project/tools" "$project/samples" "$project/views"
git -C "$project" init -q

failures=0
clock=0
session=

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

timestamp() {
  clock=$((clock + 1))
  printf '2026-01-01T%02d:%02d:%02dZ' $((clock / 3600)) $((clock / 60 % 60)) $((clock % 60))
}

transcript() {
  printf '%s/%s.jsonl' "$transcripts" "$session"
}

start() {
  session="$1"
  : >"$(transcript)"
  prompt "${2:-Fix the cart total.}"
}

append() {
  local file="${2:-$(transcript)}"

  printf '%s\n' "$1" >>"$file"
}

prompt() {
  append "$(jq -nc --arg time "$(timestamp)" --arg text "$1" '{type: "user", timestamp: $time, message: {role: "user", content: $text}}')"
}

tool() {
  local name="$1" input="$2" output="${3:-ok}" file="${4:-}"
  local identifier="toolu_$clock$RANDOM"

  append "$(jq -nc --arg time "$(timestamp)" --arg id "$identifier" --arg name "$name" --argjson input "$input" \
    '{type: "assistant", timestamp: $time, message: {role: "assistant", content: [{type: "tool_use", id: $id, name: $name, input: $input}]}}')" "$file"
  append "$(jq -nc --arg time "$(timestamp)" --arg id "$identifier" --arg output "$output" \
    '{type: "user", timestamp: $time, message: {role: "user", content: [{type: "tool_result", tool_use_id: $id, content: $output}]}}')" "$file"
}

edit() {
  tool Edit "$(jq -nc --arg path "$1" '{file_path: $path, old_string: "a", new_string: "b"}')" "ok" "${2:-}"
}

run() {
  tool Bash "$(jq -nc --arg command "$1" '{command: $command}')" "${2:-ok}" "${3:-}"
}

stop() {
  local message="$1" agent="${2:-}"

  jq -nc --arg session "$session" --arg transcript "$(transcript)" --arg cwd "$project" --arg message "$message" --arg agent "$agent" \
    '{session_id: $session, transcript_path: $transcript, cwd: $cwd, stop_hook_active: false, last_assistant_message: $message} + (if $agent == "" then {} else {agent_id: $agent} end)' \
    | sh "$hook" turn
}

start ui-missing
edit "$project/src/components/Cart.vue"
run 'npx vitest run tests/cart.test.ts'
ui_missing="$(stop 'Done. The cart works now.')"
expect 'a UI change without a visual check blocks' '"decision": "block".*`src/components/Cart.vue`.*screenshot' "$ui_missing"
expect 'a UI change without a visual check blocks once' '^$' "$(stop 'Done. The cart works now.')"
edit "$project/src/components/Cart.vue"
expect 'a new edit to the UI blocks again' '"decision": "block".*Cart.vue' "$(stop 'Done. The cart works now.')"

start ui-screenshot-tool
edit "$project/src/components/Cart.vue"
tool mcp__browser__take_screenshot '{"url": "http://localhost:3000/cart"}'
expect 'a screenshot tool after the UI edit counts' '^$' "$(stop 'Done: the screenshot of the cart shows the new total.')"

start ui-screenshot-action
edit "$project/src/components/Cart.vue"
tool computer '{"action": "screenshot"}'
expect 'a screenshot action after the UI edit counts' '^$' "$(stop 'Done: the screenshot of the cart shows the new total.')"

start ui-image
edit "$project/src/components/Cart.vue"
run "npx playwright screenshot http://localhost:3000/cart $scratch/cart-after.png"
tool Read "$(jq -nc --arg path "$scratch/cart-after.png" '{file_path: $path}')"
expect 'an image a command made and the agent read counts' '^$' "$(stop 'Done: `cart-after.png` shows the new total.')"

start ui-old-image
run "npx playwright screenshot http://localhost:3000/cart $scratch/cart-before.png"
edit "$project/src/components/Cart.vue"
tool Read "$(jq -nc --arg path "$scratch/cart-before.png" '{file_path: $path}')"
expect 'an image made before the edit does not count' '"decision": "block".*Cart.vue' "$(stop 'Done: `cart-before.png` shows the new total.')"

start behaviour-missing
edit "$project/app/Order.php"
run 'php artisan test --filter=OrderTest' 'Tests: 4 passed'
run 'php vendor/bin/phpstan analyse app/Order.php'
behaviour_missing="$(stop 'Fixed.')"
expect 'a behaviour change with only tests and linters blocks' '"decision": "block".*app/Order.php.*real data' "$behaviour_missing"
expect 'the block does not ask for a screenshot of a behaviour change' '^0$' "$(printf '%s' "$behaviour_missing" | grep -c screenshot || true)"

start behaviour-http
edit "$project/app/order.py"
run 'curl -s http://localhost:8000/api/orders/7' '{"total": 42}'
expect 'a request to the app after the edit counts' '^$' "$(stop 'Fixed: `curl -s http://localhost:8000/api/orders/7` now returns the total.')"

start behaviour-uncited
edit "$project/app/order.py"
run 'curl -s http://localhost:8000/api/orders/7' '{"total": 42}'
expect 'evidence the reply does not cite blocks' '"decision": "block".*Cite it' "$(stop 'Fixed.')"
expect 'an uncited reply blocks once' '^$' "$(stop 'Fixed.')"

start behaviour-script
edit "$project/tools/parse.py"
run 'python3 tools/parse.py samples/order.json' 'total=42'
expect 'running the changed script on a sample counts' '^$' "$(stop 'Fixed: `python3 tools/parse.py samples/order.json` prints total=42.')"

start behaviour-in-place
edit "$project/tools/parse.py"
run "perl -pi -e 's/total/sum/' tools/parse.py"
expect 'an in-place rewrite of the changed script does not count' '"decision": "block".*tools/parse.py' "$(stop 'Fixed: `tools/parse.py` now sums.')"

start behaviour-package-script
edit "$project/tools/parse.py"
run 'npm run --silent lint:check'
run 'npm run report'
expect 'a package script without input does not count' '"decision": "block".*tools/parse.py' "$(stop 'Fixed: `npm run report` passes.')"

start behaviour-package-script-input
edit "$project/tools/parse.py"
run 'npm run --silent parse:local -- samples/order.json' 'total=42'
expect 'a package script run on an input counts' '^$' "$(stop 'Fixed: `npm run --silent parse:local -- samples/order.json` prints total=42.')"

start behaviour-data-tool
edit "$project/app/order.py"
tool mcp__warehouse__run_query '{"sql": "select total from orders where id = 7"}' '42'
expect 'a data tool call after the edit counts' '^$' "$(stop 'Fixed: `select total from orders where id = 7` returns 42.')"

start behaviour-grep-sql
edit "$project/app/order.py"
run 'grep -rn "select total from orders" app'
expect 'a search for SQL text does not count' '"decision": "block".*app/order.py' "$(stop 'Fixed: `grep -rn "select total from orders" app` finds it.')"

start behaviour-test-in-url
edit "$project/app/order.py"
run 'curl -s http://localhost:8000/test/orders/7' '{"total": 42}'
expect 'a request whose URL says test still counts' '^$' "$(stop 'Fixed: `curl -s http://localhost:8000/test/orders/7` returns the total.')"

start behaviour-syntax-check
edit "$project/app/Order.php"
run 'php -l app/Order.php' 'No syntax errors detected'
run 'python3 -m py_compile app/Order.php'
expect 'a syntax check does not count' '"decision": "block".*app/Order.php' "$(stop 'Fixed: `php -l app/Order.php` finds no errors.')"

start behaviour-bun-script
edit "$project/tools/parse.ts"
run 'bun tools/parse.ts samples/order.json' 'total=42'
expect 'running the changed script with bun counts' '^$' "$(stop 'Fixed: `bun tools/parse.ts samples/order.json` prints total=42.')"

start ui-listed-image
edit "$project/src/components/Cart.vue"
run "ls $project/screens/cart-old.png"
tool Read "$(jq -nc --arg path "$project/screens/cart-old.png" '{file_path: $path}')" 'image'
expect 'reading an image that was only listed does not count' '"decision": "block".*Cart.vue' "$(stop 'Done: `cart-old.png` shows the new total.')"

start behaviour-test-script
edit "$project/tools/parse.py"
run 'python3 tests/parse.py'
expect 'a test script sharing the changed file name does not count' '"decision": "block".*tools/parse.py' "$(stop 'Fixed: `python3 tests/parse.py` passes.')"

start behaviour-sql-in-title
edit "$project/app/order.py"
run "gh pr create --title 'Select rows from the cart' --body x"
expect 'SQL-like words in another command do not count' '"decision": "block".*app/order.py' "$(stop 'Fixed: `gh pr create` opened it.')"

start behaviour-database-named-test
edit "$project/app/order.py"
run "mysql test -e 'select total from orders'" '42'
expect 'a database named test still counts' '^$' "$(stop "Fixed: \`mysql test -e 'select total from orders'\` returns 42.")"

start behaviour-linter-word-in-url
edit "$project/app/order.py"
run 'curl -s http://localhost:8000/products/black' '{"total": 42}'
expect 'a linter name in a URL still counts' '^$' "$(stop 'Fixed: `curl -s http://localhost:8000/products/black` returns the total.')"

start behaviour-unrelated-tool
edit "$project/app/order.py"
tool mcp__github__get_pull_request '{"number": 12}' '{}'
tool mcp__notion__notion-fetch '{"id": "x"}' '{}'
expect 'a code host or notes tool does not count' '"decision": "block".*app/order.py' "$(stop 'Fixed.')"

start behaviour-screenshot-word
edit "$project/app/order.py"
run 'curl -s http://localhost:8000/api/orders/7' '{"total": 42}'
expect 'the word screenshot does not cite a request' '"decision": "block".*Cite it' "$(stop 'Fixed. No screenshot needed.')"

start behaviour-include-flag
edit "$project/tools/parse.rb"
run 'ruby -Ilib tools/parse.rb samples/order.json' 'total=42'
expect 'an include flag is not an in-place edit' '^$' "$(stop 'Fixed: `ruby -Ilib tools/parse.rb samples/order.json` prints total=42.')"

start behaviour-workflow-script
edit "$project/.github/scripts/release.py"
expect 'a script under .github is behaviour' '"decision": "block".*release.py' "$(stop 'Done.')"

start behaviour-php-ending-in-test
edit "$project/app/Contest.php"
expect 'a PHP class ending in test is behaviour' '"decision": "block".*Contest.php' "$(stop 'Done.')"

start ui-grepped-image
edit "$project/src/components/Cart.vue"
run "ls $project/screens | grep cart-old.png"
tool Read "$(jq -nc --arg path "$project/screens/cart-old.png" '{file_path: $path}')" 'image'
expect 'reading an image a search found does not count' '"decision": "block".*Cart.vue' "$(stop 'Done: `cart-old.png` shows the new total.')"

start behaviour-earlier
run 'curl -s http://localhost:8000/api/orders/7'
edit "$project/app/order.py"
expect 'a run before the edit does not count' '"decision": "block".*app/order.py' "$(stop 'Fixed: `curl -s http://localhost:8000/api/orders/7` returns the total.')"

readonly other_project="$temporary_root/billing"
mkdir -p "$other_project/lib"
git -C "$other_project" init -q

start two-repositories
edit "$project/app/order.py"
expect 'a gap in one repository blocks' '"decision": "block".*app/order.py' "$(stop 'Fixed.')"
edit "$other_project/lib/invoice.py"
two_repositories="$(stop 'Fixed.')"
expect 'a new gap in another repository blocks' '"decision": "block".*lib/invoice.py' "$two_repositories"
expect 'a gap already reported is not repeated for another repository'"'"'s edit' '^0$' "$(printf '%s' "$two_repositories" | grep -c 'order.py' || true)"

start both
edit "$project/src/components/Cart.vue"
edit "$project/app/order.py"
run 'curl -s http://localhost:8000/api/orders/7'
both="$(stop 'Fixed: `curl -s http://localhost:8000/api/orders/7` returns the total.')"
expect 'a change to both still needs the visual check' '"decision": "block".*Cart.vue.*screenshot' "$both"
expect 'a change to both is satisfied for behaviour by the request' '^0$' "$(printf '%s' "$both" | grep -c 'order.py' || true)"

start docs-only
edit "$project/README.md"
edit "$project/docs/guide.md"
expect 'a docs-only change needs no evidence' '^$' "$(stop 'Done.')"

start tests-only
edit "$project/tests/test_order.py"
expect 'a tests-only change needs no evidence' '^$' "$(stop 'Done.')"

start config-only
edit "$project/config/app.yaml"
edit "$project/package.json"
edit "$project/.prettierrc"
edit "$project/.gitattributes"
expect 'a config-only change needs no evidence' '^$' "$(stop 'Done.')"

start outside
edit "$scratch/notes.py"
expect 'an edit outside any repository needs no evidence' '^$' "$(stop 'Done.')"

start no-claim
edit "$project/app/order.py"
expect 'a reply without a claim is silent' '^$' "$(stop 'I changed the order total. Next I call the endpoint.')"
expect 'a not-done-yet status is silent' '^$' "$(stop 'The fix is not done yet: I still have to call the endpoint.')"

start question
edit "$project/app/order.py"
prompt 'Why does the total round down?'
expect 'a reply to a question without edits is silent' '^$' "$(stop 'It rounds down because of integer division, which is fixed.')"

start subagent-reply
edit "$project/app/order.py"
expect 'a subagent reply is left to its parent' '^$' "$(stop 'Fixed.' helper)"

start delegated
mkdir -p "$transcripts/delegated/subagents"
edit "$project/src/components/Cart.vue" "$transcripts/delegated/subagents/agent-helper.jsonl"
tool mcp__browser__take_screenshot '{}' 'image' "$transcripts/delegated/subagents/agent-helper.jsonl"
expect 'a subagent'"'"'s visual check counts for the parent' '^$' "$(stop 'Done: the helper took a screenshot of the cart.')"

printf 'handoff * app/*.py ! grep -l broken $FILES\n' >"$XDG_CONFIG_HOME/agents/verify-changes"
start handoff-and-gap
printf 'total = 42\n' >"$project/app/order.py"
edit "$project/app/order.py"
jq -nc --arg session "$session" --arg path "$project/app/order.py" '{session_id: $session, tool_input: {file_path: $path}}' | sh "$hook" edit >/dev/null
handoff_and_gap="$(stop 'Fixed.')"
expect 'a handoff report next to an evidence gap names the file' 'handoff.*app/order.py.*real data' "$handoff_and_gap"
expect 'a handoff report next to an evidence gap does not ask the general questions again' '^0$' "$(printf '%s' "$handoff_and_gap" | grep -c 'Passing tests do not prove' || true)"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
evidence ui *.screen
evidence data-command \bshopctl\b
evidence visual \bsnap_page\b
EOF

start configured-ui
edit "$project/screens/cart.screen"
expect 'a configured UI pattern needs a visual check' '"decision": "block".*cart.screen.*screenshot' "$(stop 'Done.')"
tool snap_page '{}'
edit "$project/app/order.py"
run 'shopctl orders show 7' 'total 42'
expect 'configured evidence patterns count' '^$' "$(stop 'Fixed: `shopctl orders show 7` prints total 42.')"

start configured-visual
edit "$project/screens/cart.screen"
tool snap_page '{}'
expect 'a configured visual tool counts' '^$' "$(stop 'Done: the screenshot shows the cart.')"

if ((failures > 0)); then
  exit 1
fi

printf 'evidence tests passed\n'
