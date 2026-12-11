#!/usr/bin/env bash
# shellcheck disable=SC2016 # check commands hold literal $FILES and replies hold literal Markdown backticks
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-verify-test.XXXXXX")"
readonly temporary_root
background_pid=

cleanup() {
  if [[ -n "$background_pid" ]]; then
    kill "$background_pid" 2>/dev/null || true
  fi

  rm -rf "$temporary_root"
}

trap cleanup EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/verify-changes.sh"
readonly project="$temporary_root/project"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"
export AGENTS_LINTERS=off

mkdir -p "$XDG_CONFIG_HOME/agents" "$project/src"
git -C "$project" init -q
printf 'clean\n' >"$project/src/good.txt"
printf 'broken\n' >"$project/src/bad.txt"
printf 'notes\n' >"$project/README.md"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
edit * src/*.txt ! grep -l broken $FILES
turn * src/*.txt ! grep -l broken $FILES
turn * README.md missing-checker $FILES
EOF

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

run_hook() {
  local phase="$1" input="$2"

  printf '%s' "$input" | sh "$hook" "$phase"
}

edit_event() {
  printf '{"session_id":"test","tool_input":{"file_path":"%s"}}' "$1"
}

expect 'a passing edit is silent' '^$' "$(run_hook edit "$(edit_event "$project/src/good.txt")")"
expect 'an unmatched file is silent' '^$' "$(run_hook edit "$(edit_event "$project/README.md")")"
expect 'a failing edit blocks' '"decision": "block".*src/bad.txt' "$(run_hook edit "$(edit_event "$project/src/bad.txt")")"
expect 'the same failure is not reported again' '^$' "$(run_hook edit "$(edit_event "$project/src/bad.txt")")"
turn_output="$(run_hook turn '{"session_id":"test"}')"
expect 'a failing turn blocks' '"decision": "block".*bad.txt' "$turn_output"
expect 'a missing checker is skipped' '^0$' "$(printf '%s' "$turn_output" | grep -c missing-checker || true)"
expect 'a repeated failure stops blocking' '"systemMessage"' "$(run_hook turn '{"session_id":"test","stop_hook_active":true}')"

printf 'fixed\n' >"$project/src/bad.txt"
run_hook edit "$(edit_event "$project/src/bad.txt")" >/dev/null
expect 'a fixed turn is silent' '^$' "$(run_hook turn '{"session_id":"test"}')"
expect 'a clean turn clears its state' '^$' "$(find "$XDG_STATE_HOME/agents/verify-changes" -name 'test.json')"
expect 'another session is unaffected' '^$' "$(run_hook turn '{"session_id":"other"}')"

bash_event='{"session_id":"bash","tool_name":"Bash","tool_use_id":"one","cwd":"'"$project"'","tool_input":{"command":"git pull"}}'
printf 'broken\n' >"$project/src/good.txt"
expect 'a file changed by a shell command is not checked' '^$' "$(run_hook edit "$bash_event")"
expect 'a shell change is not run through configured turn checks' '^$' "$(run_hook turn '{"session_id":"bash"}')"
printf 'clean\n' >"$project/src/good.txt"

printf 'broken\n' >"$project/src/café.txt"
expect 'a non-ASCII path is checked' '"decision": "block".*src/caf[^"]*\.txt' "$(run_hook edit "$(edit_event "$project/src/café.txt")")"
rm "$project/src/café.txt"
run_hook turn '{"session_id":"test"}' >/dev/null

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
turn * src/*.txt date +%N; false
EOF
run_hook edit "$(edit_event "$project/src/good.txt")" >/dev/null
expect 'a turn check with changing output blocks once' '"decision": "block"' "$(run_hook turn '{"session_id":"test"}')"
expect 'a turn check with changing output stops blocking after one retry' '"systemMessage"' "$(run_hook turn '{"session_id":"test","stop_hook_active":true}')"

readonly meeting="$temporary_root/meeting"
mkdir -p "$meeting"
cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<EOF
turn * src/*.txt touch $meeting/first; for wait in \$(seq 50); do [ -f $meeting/second ] && exit 0; sleep 0.1; done; echo first waited alone; false
turn * src/*.txt touch $meeting/second; for wait in \$(seq 50); do [ -f $meeting/first ] && exit 0; sleep 0.1; done; echo second waited alone; false
EOF
run_hook edit "$(edit_event "$project/src/good.txt")" >/dev/null
expect 'a repository'"'"'s turn checks run side by side' '^$' "$(run_hook turn '{"session_id":"test"}')"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
env export VERIFY_MARKER="loaded from env"
edit * README.md printf 'marker=%s' "$VERIFY_MARKER"; false
EOF
expect 'the env line is applied to checks' 'marker=loaded from env' "$(run_hook edit '{"session_id":"env","tool_input":{"file_path":"'"$project"'/README.md"}}')"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
edit * README.md printf 'phase=%s' "$VERIFY_CHANGES_PHASE"; false
EOF
expect 'checks are told which phase runs them' 'phase=edit' "$(run_hook edit '{"session_id":"phase","tool_input":{"file_path":"'"$project"'/README.md"}}')"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
edit * README.md cat "$ADDED_LINES"; false
EOF
readme_event() {
  printf '{"session_id":"lines-%s","tool_name":"Edit","tool_use_id":"%s","tool_input":{"file_path":"%s/README.md"}}' "$1" "$1" "$project"
}

printf 'notes\nwork in progress by the user\n' >"$project/README.md"
run_hook before-tool "$(readme_event added)"
printf 'notes\nwork in progress by the user\nadded by the agent\n' >"$project/README.md"
added_output="$(run_hook edit "$(readme_event added)")"
expect 'checks receive the lines the edit added' 'README.md:3"' "$added_output"
expect 'the user'"'"'s uncommitted lines are not passed as added' '^0$' "$(printf '%s' "$added_output" | grep -c 'README.md:2' || true)"

run_hook before-tool "$(readme_event moved)"
printf 'added by the agent\nnotes\nwork in progress by the user\n' >"$project/README.md"
expect 'lines an edit only moved are not passed to checks as added' '^$' "$(run_hook edit "$(readme_event moved)" | grep -o 'README.md:[0-9]' || true)"

expect 'an edit without a capture passes no added lines' '^$' "$(run_hook edit "$(readme_event uncaptured)" | grep -o 'README.md:[0-9]' || true)"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
handoff * src/*.txt ! grep -l broken $FILES
EOF
printf 'broken\n' >"$project/src/bad.txt"
expect 'a failing handoff reports the file' 'Handoff checks failed.*bad.txt' "$(cd "$project" && sh "$hook" handoff || true)"
expect 'a failing handoff exits non-zero' '^1$' "$(
  cd "$project" && sh "$hook" handoff >/dev/null
  printf '%s' "$?"
)"
printf 'fixed\n' >"$project/src/bad.txt"
expect 'a passing handoff says so' 'Handoff checks passed' "$(cd "$project" && sh "$hook" handoff)"
printf 'edited again\n' >"$project/src/bad.txt"
run_hook edit '{"session_id":"subagent-claim","agent_id":"helper","tool_input":{"file_path":"'"$project"'/src/bad.txt"}}' >/dev/null
subagent_claim="$(run_hook turn '{"session_id":"subagent-claim","agent_id":"helper","stop_hook_active":false,"last_assistant_message":"Done."}')"
expect 'a subagent that claims finished work after an unchecked edit is still told to run the handoff' 'says the work is finished.*handoff' "$subagent_claim"
expect 'a subagent is not asked for real-data or screenshot proof' '^0$' "$(printf '%s' "$subagent_claim" | grep -ciE 'screenshot|real data' || true)"
run_hook edit '{"session_id":"main-claim","tool_input":{"file_path":"'"$project"'/src/bad.txt"}}' >/dev/null
main_claim="$(run_hook turn '{"session_id":"main-claim","stop_hook_active":false,"last_assistant_message":"Done."}')"
expect 'a finished claim asks whether it ran against real data' 'says the work is finished.*real data' "$main_claim"
expect 'a finished claim asks for a screenshot from the worktree' 'worktree.*screenshot' "$main_claim"
expect 'a finished claim says tests alone are not proof' 'tests.*not prove' "$main_claim"
expect 'a finished claim still asks for the handoff' 'handoff' "$main_claim"
printf 'fixed\n' >"$project/src/bad.txt"

rm "$XDG_CONFIG_HOME/agents/verify-changes"
expect 'no settings file is silent' '^$' "$(run_hook edit "$(edit_event "$project/src/bad.txt")")"
expect 'a handoff without settings runs the bundled checks' 'Handoff checks passed' "$(cd "$project" && sh "$hook" handoff)"

readonly branch_project="$temporary_root/branch-project"

commit_all() {
  git -C "$branch_project" add -A
  git -C "$branch_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q -m "$1"
}

git init -q -b main "$branch_project"
printf 'export const legacy = ready ? first : fallback ? second : third;\n' >"$branch_project/legacy.ts"
commit_all base
git -C "$branch_project" update-ref refs/remotes/origin/main HEAD
git -C "$branch_project" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main

git -C "$branch_project" switch -q -c nested-ternary
printf 'export const pick = ready ? first : fallback ? second : third;\n' >"$branch_project/pick.ts"
commit_all 'add pick'
expect 'a handoff style-checks lines committed without a tool event' 'Handoff checks failed.*pick.ts:1 more than one ternary' "$(cd "$branch_project" && sh "$hook" handoff || true)"

git -C "$branch_project" switch -q -c clean-addition main
printf 'export const ready = true;\n' >>"$branch_project/legacy.ts"
commit_all 'add ready'
expect 'a handoff style-checks only the lines the branch added' 'Handoff checks passed on 1 changed file' "$(cd "$branch_project" && sh "$hook" handoff 2>&1 || true)"

printf 'export const late = ready ? first : fallback ? second : third;\n' >>"$branch_project/legacy.ts"
printf 'export const draft = ready ? first : fallback ? second : third;\n' >"$branch_project/draft.ts"
uncommitted_output="$(cd "$branch_project" && sh "$hook" handoff || true)"
expect 'a handoff style-checks uncommitted lines' 'legacy.ts:3 more than one ternary' "$uncommitted_output"
expect 'a handoff style-checks every line of an untracked file' 'draft.ts:1 more than one ternary' "$uncommitted_output"
expect 'a handoff leaves trunk lines of a changed file alone' '^0$' "$(printf '%s' "$uncommitted_output" | grep -c 'legacy.ts:1 ' || true)"
git -C "$branch_project" checkout -q -- legacy.ts
rm "$branch_project/draft.ts"

git -C "$branch_project" switch -q -c renamed main
git -C "$branch_project" mv legacy.ts moved.ts
printf 'export const ready = true;\n' >>"$branch_project/moved.ts"
commit_all 'move legacy'
expect 'a handoff style-checks only the changed lines of a moved file' 'Handoff checks passed on 1 changed file' "$(cd "$branch_project" && sh "$hook" handoff 2>&1 || true)"

git -C "$branch_project" switch -q -c cut-and-paste main
printf 'export const legacy = ready ? first : fallback ? second : third;\n' >"$branch_project/pasted.ts"
printf 'export const ready = true;\n' >"$branch_project/legacy.ts"
commit_all 'move the legacy line to another file'
expect 'a handoff leaves a line moved unchanged to another file alone' 'Handoff checks passed on 2 changed file' "$(cd "$branch_project" && sh "$hook" handoff 2>&1 || true)"

git -C "$branch_project" switch -q -c spaced-paste main
printf 'export const other = 1;\n' >"$branch_project/spaced name.ts"
commit_all 'add a file with a space'
printf 'export const other = 1;\nexport const legacy = ready ? first : fallback ? second : third;\n' >"$branch_project/spaced name.ts"
printf 'export const ready = true;\n' >"$branch_project/legacy.ts"
commit_all 'move the legacy line to the spaced file'
expect 'a line moved into a file with a space in its name is left alone' 'Handoff checks passed on 2 changed file' "$(cd "$branch_project" && sh "$hook" handoff 2>&1 || true)"

paste_event() {
  printf '{"session_id":"paste","tool_name":"Write","tool_use_id":"%s","cwd":"%s","tool_input":{"file_path":"%s/%s"}}' "$1" "$branch_project" "$branch_project" "$1"
}

git -C "$branch_project" switch -q -c edit-paste main
printf 'edit * *.ts cat "$ADDED_LINES"; false\n' >"$XDG_CONFIG_HOME/agents/verify-changes"
printf 'export const ready = true;\n' >"$branch_project/legacy.ts"
run_hook before-tool "$(paste_event c.ts)" >/dev/null
printf 'export const legacy = ready ? first : fallback ? second : third;\n' >"$branch_project/c.ts"
expect 'an edit pasting a line cut from another file passes no added lines' '^$' "$(run_hook edit "$(paste_event c.ts)" | grep -o 'c.ts:[0-9]' || true)"
run_hook before-tool "$(paste_event b.ts)" >/dev/null
printf 'export const legacy = ready ? first : fallback ? second : third;\n' >"$branch_project/b.ts"
expect 'a second copy of a cut line is passed as added, whatever the file order' 'b.ts:1' "$(run_hook edit "$(paste_event b.ts)")"
git -C "$branch_project" config diff.noprefix true
run_hook before-tool "$(paste_event legacy.ts)" >/dev/null
printf 'export const ready = true;\n++count;\n' >"$branch_project/legacy.ts"
expect 'an edit to a tracked file passes its added lines whatever the diff prefix setting' 'legacy.ts:2' "$(run_hook edit "$(paste_event legacy.ts)")"
git -C "$branch_project" config --unset diff.noprefix
printf 'ignored.ts\n' >"$branch_project/.gitignore"
run_hook before-tool "$(paste_event ignored.ts)" >/dev/null
printf 'export const ignored = 1;\n' >"$branch_project/ignored.ts"
expect 'an edit to an ignored file passes its added lines' 'ignored.ts:1' "$(run_hook edit "$(paste_event ignored.ts)")"
rm "$XDG_CONFIG_HOME/agents/verify-changes" "$branch_project/b.ts" "$branch_project/c.ts" "$branch_project/ignored.ts" "$branch_project/.gitignore"
git -C "$branch_project" checkout -q -- legacy.ts

git -C "$branch_project" switch -q -c reported-once main
printf 'export const once = ready ? first : fallback ? second : third;\n' >"$branch_project/once.ts"
commit_all 'add once'
expect 'a handoff style finding fails the first time' 'Handoff checks failed.*once.ts:1 more than one ternary' "$(cd "$branch_project" && sh "$hook" handoff || true)"
expect 'a kept handoff style finding passes later runs and says so' 'Handoff checks passed.*reported before' "$(cd "$branch_project" && sh "$hook" handoff 2>&1 || true)"
printf 'export const twice = ready ? first : fallback ? second : third;\n' >>"$branch_project/once.ts"
second_output="$(cd "$branch_project" && sh "$hook" handoff || true)"
expect 'a new handoff style finding fails again' 'Handoff checks failed.*once.ts:2 more than one ternary' "$second_output"
expect 'a new handoff style finding does not repeat the kept one' '^0$' "$(printf '%s' "$second_output" | grep -c 'once.ts:1 ' || true)"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
edit * src/moved.txt grep -Hn broken $FILES; ! grep -q broken $FILES
turn * src/kept.txt grep -Hn broken $FILES; ! grep -q broken $FILES
turn * src/delegated.txt ! grep -l broken $FILES
EOF

moved_event() {
  printf '{"session_id":"moved","tool_name":"Edit","tool_input":{"file_path":"%s/src/%s"}}' "$project" "$1"
}

printf 'broken\n' >"$project/src/moved.txt"
expect 'an edit finding blocks the first time' '"decision": "block".*src/moved.txt:1:broken' "$(run_hook edit "$(moved_event moved.txt)")"
printf 'intro\nbroken\n' >"$project/src/moved.txt"
expect 'an edit finding whose line only moved is not reported again' '^$' "$(run_hook edit "$(moved_event moved.txt)")"
printf 'intro\nbroken\nbroken again\n' >"$project/src/moved.txt"
moved_output="$(run_hook edit "$(moved_event moved.txt)")"
expect 'a new edit finding in the same file is reported' '"decision": "block".*src/moved.txt:3:broken again' "$moved_output"
expect 'a new edit finding does not repeat the moved one' '^0$' "$(printf '%s' "$moved_output" | grep -c 'moved.txt:2:' || true)"

printf 'broken\n' >"$project/src/kept.txt"
run_hook edit "$(moved_event kept.txt)" >/dev/null
expect 'a turn finding blocks the first time' '"decision": "block".*src/kept.txt:1:broken' "$(run_hook turn '{"session_id":"moved"}')"
expect 'a turn finding that stays after one retry notifies' '"systemMessage"' "$(run_hook turn '{"session_id":"moved","stop_hook_active":true}')"
printf 'intro\nbroken\n' >"$project/src/kept.txt"
run_hook edit "$(moved_event kept.txt)" >/dev/null
expect 'a turn finding whose line only moved does not block a later turn' '^$' "$(run_hook turn '{"session_id":"moved"}')"
printf 'intro\nbroken\nbroken again\n' >"$project/src/kept.txt"
run_hook edit "$(moved_event kept.txt)" >/dev/null
kept_output="$(run_hook turn '{"session_id":"moved"}')"
expect 'a new turn finding blocks' '"decision": "block".*src/kept.txt:3:broken again' "$kept_output"
expect 'a new turn finding does not repeat the moved one' '^0$' "$(printf '%s' "$kept_output" | grep -c 'kept.txt:2:' || true)"
run_hook turn '{"session_id":"moved","stop_hook_active":true}' >/dev/null

printf 'broken\n' >"$project/src/delegated.txt"
run_hook edit '{"session_id":"lead","agent_id":"helper","agent_type":"general-purpose","tool_name":"Edit","tool_input":{"file_path":"'"$project"'/src/delegated.txt"}}' >/dev/null
expect 'a turn does not check files a subagent edited' '^$' "$(run_hook turn '{"session_id":"lead"}')"
run_hook edit '{"session_id":"lead","tool_name":"Edit","tool_input":{"file_path":"'"$project"'/src/delegated.txt"}}' >/dev/null
expect 'a turn checks files the session itself edited' '"decision": "block".*delegated.txt' "$(run_hook turn '{"session_id":"lead"}')"
rm "$XDG_CONFIG_HOME/agents/verify-changes" "$project/src/moved.txt" "$project/src/kept.txt" "$project/src/delegated.txt"

timed_out_check() {
  local phase="$1"

  python3 -I -B - "$repository_root/resources/payload/.agents/hooks" "$phase" <<'EOF'
import subprocess
import sys

sys.path.insert(0, sys.argv[1])

from agent_hooks import check_runner


def time_out(command, timeout, **options):
    raise subprocess.TimeoutExpired(command, timeout)


check_runner.run_grouped = time_out
check = check_runner.Check(sys.argv[2], "*", "*", "slow-check")
print(check_runner.run_check(check_runner.Config("", []), ".", check, ["file.txt"], {}))
EOF
}

expect 'a turn check stays inside the Stop hook budget' 'timed out after 150s' "$(timed_out_check turn)"
expect 'a handoff check has room for a cold full analysis' 'timed out after 600s' "$(timed_out_check handoff)"

script_event() {
  printf '{"session_id":"builtin","tool_name":"Edit","tool_use_id":"%s","tool_input":{"file_path":"%s"}}' "$1" "$2"
}

printf 'export const ready = true;\n' >"$project/src/guard.ts"
run_hook before-tool "$(script_event guard "$project/src/guard.ts")"
printf 'export const ready = true;\nif (ready) return;\n' >"$project/src/guard.ts"
expect 'the style check runs without settings' '"decision": "block".*guard.ts:2 if without braces' "$(run_hook edit "$(script_event guard "$project/src/guard.ts")")"

mkdir -p "$project/app/Models"
run_hook before-tool "$(script_event model "$project/app/Models/Order.php")"
printf '<?php\n\ndeclare(strict_types=1);\n\nfinal class Order\n{\n}\n' >"$project/app/Models/Order.php"
run_hook edit "$(script_event model "$project/app/Models/Order.php")" >/dev/null
expect 'the PHPStan rules skip a repository without PHPStan' '^0$' "$(run_hook turn '{"session_id":"builtin"}' | grep -c 'phpstan' || true)"

readonly shell_project="$temporary_root/shell-project"

shell_commit() {
  git -C "$shell_project" add -A
  git -C "$shell_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q -m "$1"
}

shell_turn() {
  run_hook turn '{"session_id":"shell","cwd":"'"$shell_project"'"}'
}

shell_edit_event() {
  printf '{"session_id":"shell","tool_name":"Edit","tool_use_id":"%s","cwd":"%s","tool_input":{"file_path":"%s/%s"}}' "$1" "$shell_project" "$shell_project" "$2"
}

git init -q -b main "$shell_project"
printf 'export const ready = true;\n' >"$shell_project/pick.ts"
printf 'if (legacy) return;\n' >"$shell_project/legacy.ts"
shell_commit base
git -C "$shell_project" update-ref refs/remotes/origin/main HEAD
git -C "$shell_project" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main
git -C "$shell_project" switch -q -c work

expect 'a turn with nothing changed in the repository is silent' '^$' "$(shell_turn)"
perl -pi -e 's/$/\nif (ready) return;/' "$shell_project/pick.ts"
shell_output="$(shell_turn)"
expect 'a turn style-checks lines a shell command added' '"decision": "block".*pick.ts:2 if without braces' "$shell_output"
expect 'a turn leaves lines from before the branch alone' '^0$' "$(printf '%s' "$shell_output" | grep -c 'legacy.ts' || true)"
expect 'a kept turn style finding is not reported again' '^$' "$(shell_turn)"
expect 'a turn with nothing changed since the last check is silent' '^$' "$(shell_turn)"

perl -pi -e 's/$/\nif (done) return;/ if $. == 2' "$shell_project/pick.ts"
expect 'another shell edit to an already changed file is checked' '"decision": "block".*pick.ts:3 if without braces' "$(shell_turn)"

printf 'export const go = done ? first : fallback ? second : third;\n' >"$shell_project/commit.ts"
shell_commit 'add commit'
expect 'a turn style-checks a commit made during the session' '"decision": "block".*commit.ts:1 more than one ternary' "$(shell_turn)"

git -C "$shell_project" switch -q -c trunk-work main
printf 'if (trunk) return;\n' >"$shell_project/trunk.ts"
shell_commit 'trunk work'
git -C "$shell_project" update-ref refs/remotes/origin/main HEAD
git -C "$shell_project" switch -q work
git -C "$shell_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false merge -q --no-edit origin/main
expect 'lines merged in from trunk are not checked at the turn' '^$' "$(shell_turn)"

run_hook before-tool "$(shell_edit_event tool pick.ts)"
printf 'if (tool) return;\n' >>"$shell_project/pick.ts"
expect 'an edit tool finding blocks at the edit' '"decision": "block".*pick.ts:4 if without braces' "$(run_hook edit "$(shell_edit_event tool pick.ts)")"
expect 'a turn does not repeat a finding the edit already reported' '^$' "$(shell_turn)"

printf 'pub fn ready() -> bool {\n    // always ready\n    true\n}\n' >"$shell_project/lib.rs"
expect 'a turn style-checks a Rust file a shell command wrote' '"decision": "block".*lib.rs:2 comment' "$(shell_turn)"

long_function() {
  printf 'export function grow(): void {\n'
  for number in $(seq 1 "$1"); do
    printf '  step%s();\n' "$number"
  done
  printf '}\n'
}

long_function 52 >"$shell_project/grow.ts"
expect 'a turn reports a function past the length limit' '"decision": "block".*grow.ts:1 function of 54 lines' "$(shell_turn)"
long_function 53 >"$shell_project/grow.ts"
expect 'a kept long function is not reported again when it grows' '^$' "$(shell_turn)"
rm "$shell_project/grow.ts"

readonly gated_transcript="$temporary_root/gated.jsonl"
: >"$gated_transcript"

gated_turn() {
  run_hook turn '{"session_id":"gated","cwd":"'"$shell_project"'","transcript_path":"'"$gated_transcript"'"}'
}

gated_turn >/dev/null
printf 'if (unprompted) return;\n' >"$shell_project/unprompted.ts"
expect 'a turn that ran no tools skips the repository check' '^$' "$(gated_turn)"
printf '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_gate","name":"Bash","input":{}}]}}\n' >>"$gated_transcript"
expect 'a turn that ran a tool checks the repository' '"decision": "block".*unprompted.ts:1 if without braces' "$(gated_turn)"

for number in $(seq 1 17); do
  printf 'if (many%s) return;\n' "$number"
done >"$shell_project/many.ts"
printf '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_many","name":"Bash","input":{}}]}}\n' >>"$gated_transcript"
expect 'a turn shows the first findings of a long list' '"decision": "block".*many.ts:15 if without braces' "$(gated_turn)"
expect 'a retried stop does not block on style findings again' '^$' "$(run_hook turn '{"session_id":"gated","cwd":"'"$shell_project"'","transcript_path":"'"$gated_transcript"'","stop_hook_active":true}')"
expect 'the next turn shows the rest of a long list' '"decision": "block".*many.ts:17 if without braces' "$(gated_turn)"

printf 'if (elsewhere) return;\n' >"$shell_project/elsewhere.ts"
expect 'a turn names an edited repository outside the working directory' '"decision": "block".*In [^"]*shell-project, style-check\.py on[^"]*elsewhere.ts:1 if without braces' "$(run_hook turn '{"session_id":"shell","cwd":"'"$temporary_root"'"}')"

expect 'a turn outside any repository the session touched is silent' '^$' "$(run_hook turn '{"session_id":"elsewhere","cwd":"'"$temporary_root"'"}')"

seeded_event='{"session_id":"seeded","cwd":"'"$shell_project"'"}'
printf 'if (before) return;\n' >"$shell_project/before.ts"
run_hook session-start "$seeded_event"
expect 'a session leaves work already on the branch when it starts alone' '^$' "$(run_hook turn "$seeded_event")"
printf 'if (seeded) return;\n' >"$shell_project/seeded.ts"
seeded_output="$(run_hook turn "$seeded_event")"
expect 'a session checks lines it wrote after it started' '"decision": "block".*seeded.ts:1 if without braces' "$seeded_output"
expect 'a session leaves files changed before it started alone' '^0$' "$(printf '%s' "$seeded_output" | grep -c 'before.ts' || true)"

resumed_event='{"session_id":"resumed","cwd":"'"$shell_project"'"}'
run_hook session-start "$resumed_event"
printf 'if (resumed) return;\n' >"$shell_project/resumed.ts"
run_hook session-start "$resumed_event"
expect 'a resumed session still checks lines it wrote before the resume' '"decision": "block".*resumed.ts:1 if without braces' "$(run_hook turn "$resumed_event")"

readonly helper_project="$temporary_root/helper-project"
readonly family_transcript="$temporary_root/family.jsonl"
readonly helper_transcript="$temporary_root/family/subagents/agent-helper.jsonl"

family_turn() {
  run_hook turn '{"session_id":"family","cwd":"'"$temporary_root"'","transcript_path":"'"$family_transcript"'"}'
}

git init -q -b main "$helper_project"
printf 'export const ready = true;\n' >"$helper_project/clean.ts"
git -C "$helper_project" add -A
git -C "$helper_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q -m base
mkdir -p "$(dirname "$helper_transcript")"
printf '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_helper","name":"Edit","input":{}}]}}\n' >"$helper_transcript"
: >"$family_transcript"
run_hook edit '{"session_id":"family","agent_id":"helper","agent_type":"general-purpose","tool_name":"Edit","tool_input":{"file_path":"'"$helper_project"'/clean.ts"}}' >/dev/null
printf 'if (helper) return;\n' >"$helper_project/late.ts"
expect 'a running subagent'"'"'s repository is left to it at the parent'"'"'s turn' '^$' "$(family_turn)"
printf '{"agentType":"general-purpose","finished":true}' >"${helper_transcript%.jsonl}.meta.json"
expect 'a finished subagent'"'"'s repository is checked at the parent'"'"'s turn' '"decision": "block".*In [^"]*helper-project, style-check\.py on[^"]*late.ts:1 if without braces' "$(family_turn)"

readonly pauser_project="$temporary_root/pauser-project"
readonly pauser_transcript="$temporary_root/family/subagents/agent-pauser.jsonl"
readonly pauser_output="$temporary_root/pauser.output"

git init -q -b main "$pauser_project"
printf 'export const ready = true;\n' >"$pauser_project/clean.ts"
git -C "$pauser_project" add -A
git -C "$pauser_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q -m base
printf '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_pauser","name":"Edit","input":{}}]}}\n' >"$pauser_transcript"
jq -nc '{type: "assistant", message: {content: [{type: "tool_use", id: "toolu_serve", name: "Bash", input: {command: "npm run dev", description: "Serve the app", run_in_background: true}}]}}' >>"$pauser_transcript"
jq -nc --arg output "$pauser_output" '{type: "user", message: {content: [{tool_use_id: "toolu_serve", type: "tool_result", content: "running"}]}, toolUseResult: {backgroundTaskId: "bpauser", backgroundOutputPath: $output}}' >>"$pauser_transcript"
sleep 60 >"$pauser_output" 2>&1 &
background_pid=$!
run_hook edit '{"session_id":"family","agent_id":"pauser","agent_type":"general-purpose","tool_name":"Edit","tool_input":{"file_path":"'"$pauser_project"'/clean.ts"}}' >/dev/null
printf 'if (pauser) return;\n' >"$pauser_project/late.ts"
printf '{"agentType":"general-purpose","finished":true}' >"${pauser_transcript%.jsonl}.meta.json"
jq -nc '{type: "user", message: {content: "<task-notification>\n<task-id>pauser</task-id>\n<status>completed</status>\n</task-notification>"}}' >>"$family_transcript"
expect 'a paused subagent'"'"'s repository is left to it at the parent'"'"'s turn' '^$' "$(family_turn)"
jq -nc '{type: "assistant", message: {content: [{type: "tool_use", id: "toolu_stop", name: "TaskStop", input: {task_id: "pauser"}}]}}' >>"$family_transcript"
expect 'a stopped subagent'"'"'s repository is checked at the parent'"'"'s turn' '"decision": "block".*In [^"]*pauser-project, style-check\.py on[^"]*late.ts:1 if without braces' "$(family_turn)"

cat >"$XDG_CONFIG_HOME/agents/verify-changes" <<'EOF'
format * src/*.txt perl -pi -e 's/messy/tidy/' $FILES
turn * src/*.txt ! grep -l messy $FILES
EOF
printf 'messy\n' >"$project/src/format.txt"
run_hook edit '{"session_id":"format","tool_input":{"file_path":"'"$project"'/src/format.txt"}}' >/dev/null
format_output="$(run_hook turn '{"session_id":"format"}')"
expect 'a formatter fixes a changed file at the turn instead of blocking' '^\{"systemMessage": "Formatted at the end of the turn: src/format.txt"\}$' "$format_output"
expect 'the formatter rewrote the file' '^tidy$' "$(cat "$project/src/format.txt")"
run_hook edit '{"session_id":"format","tool_input":{"file_path":"'"$project"'/src/format.txt"}}' >/dev/null
expect 'a formatter that changes nothing is silent' '^$' "$(run_hook turn '{"session_id":"format"}')"
printf 'messy\n' >"$project/src/format.txt"
printf 'broken\n' >"$project/src/flagged.txt"
printf 'turn * src/flagged.txt ! grep -l broken $FILES\n' >>"$XDG_CONFIG_HOME/agents/verify-changes"
run_hook edit '{"session_id":"format","tool_input":{"file_path":"'"$project"'/src/format.txt"}}' >/dev/null
run_hook edit '{"session_id":"format","tool_input":{"file_path":"'"$project"'/src/flagged.txt"}}' >/dev/null
expect 'a blocked turn still says what the formatter changed' '"decision": "block".*Formatted at the end of the turn: src/format.txt.*flagged.txt' "$(run_hook turn '{"session_id":"format"}')"

readonly kept_project="$temporary_root/kept-project"
readonly kept_state="$XDG_STATE_HOME/agents/verify-changes/kept-kept-findings.json"

kept_edit() {
  local file="$1" content="$2" event
  event='{"session_id":"kept","tool_name":"Edit","tool_use_id":"'"$RANDOM"'","cwd":"'"$kept_project"'","tool_input":{"file_path":"'"$kept_project/$file"'"}}'
  run_hook before-tool "$event"
  printf '%b' "$content" >"$kept_project/$file"
  run_hook edit "$event"
}

kept_turn() {
  local message="$1" active="${2:-false}"
  run_hook turn '{"session_id":"kept","cwd":"'"$kept_project"'","stop_hook_active":'"$active"',"last_assistant_message":"'"$message"'"}'
}

: >"$XDG_CONFIG_HOME/agents/verify-changes"
git init -q -b main "$kept_project"
printf 'export const ready = true;\n' >"$kept_project/kept.ts"
git -C "$kept_project" add -A
git -C "$kept_project" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q -m base
git -C "$kept_project" update-ref refs/remotes/origin/main HEAD
git -C "$kept_project" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main

expect 'a keepable finding says how to keep it' '"decision": "block".*Kept findings heading.*kept.ts:2 comment' "$(kept_edit kept.ts 'export const ready = true;\n// the vendor rounds down\n')"
expect 'a reply that does not hand off is not asked for kept findings' '^$' "$(kept_turn 'I added the rounding note.')"
expect 'a handoff reply that leaves a finding unlisted blocks' '"decision": "block".*Kept findings.*kept.ts:2 comment' "$(kept_turn 'Done.')"
expect 'a listed location that only shares a file name suffix does not count' '"decision": "block".*kept.ts:2 comment' "$(kept_turn 'Done.\n\nKept findings:\n- `ept.ts:2`: the vendor contract needs the note')"
expect 'a reason that points at existing code does not count' '"decision": "block".*existing code.*kept.ts:2 comment' "$(kept_turn 'Done.\n\nKept findings:\n- `kept.ts:2` comment: the house pattern for these notes')"
expect 'a reason about an existing code path still counts' '^$' "$(kept_turn 'Done.\n\nKept findings:\n- `kept.ts:2` comment: the existing code path passes null here, so the note explains the guard')"
expect 'a handoff reply that lists the kept finding passes' '^$' "$(kept_turn 'Done.\n\n**Kept findings**\n- `kept.ts:2` comment: the vendor contract needs the note')"
expect 'the kept finding is recorded with its rule and reason' '"location": "kept.ts:2".*"rule": "comment.*"reason": "comment: the vendor contract needs the note"' "$(cat "$kept_state")"
expect 'a later handoff reply is not asked again for a kept finding' '^$' "$(kept_turn 'All set.')"
kept_edit kept.ts 'export const ready = true;\n// the vendor rounds down\n// the vendor rounds down\n' >/dev/null
expect 'a copy of a kept line is asked for at the copy' '"decision": "block".*kept.ts:3 comment' "$(kept_turn 'Done.')"
expect 'listing the copy keeps both' '^$' "$(kept_turn 'Done.\n\nKept findings:\n- `kept.ts:3` comment: the vendor contract needs the note')"
expect 'both kept copies are not asked again' '^$' "$(kept_turn 'All set.')"
kept_edit kept.ts 'export const ready = true;\n// the vendor rounds down always\n' >/dev/null
expect 'a kept line whose text changes is asked for again' '"decision": "block".*kept.ts:2 comment' "$(kept_turn 'Done.')"
kept_edit kept.ts 'export const ready = true;\n// the vendor rounds down\n// a second note\n' >/dev/null
expect 'a new finding beside a kept one is asked for on its own' '"decision": "block".*kept.ts:3 comment' "$(kept_turn 'Done.')"
kept_edit kept.ts 'export const ready = true;\n' >/dev/null
expect 'a fixed finding is no longer asked for' '^$' "$(kept_turn 'Done.')"
expect 'a fixed finding is dropped from the record' '^0$' "$(grep -c 'rounds down' "$kept_state" || true)"
kept_edit kept.ts 'export const ready = true;\n// the vendor rounds up\n' >/dev/null
expect 'a new finding listed as kept passes' '^$' "$(kept_turn 'Done.\n\nKept findings:\n- `kept.ts:2` comment: the vendor contract needs the note')"
kept_edit kept.ts 'export const ready = true;\n// the vendor rounds up\n// an unlisted note\n' >/dev/null
printf 'export const ready = true;\n' >"$kept_project/kept.ts"
expect 'a recorded finding whose line is gone never blocks' '^$' "$(kept_turn 'All set.')"
kept_edit kept.ts 'export const ready = true;\n' >/dev/null

printf 'strict if without braces\n' >"$XDG_CONFIG_HOME/agents/style-check"
expect 'a strict finding offers no keep option' '"decision": "block".*cannot be kept.*guard.ts:1 if without braces' "$(kept_edit guard.ts 'if (ready) return;\n')"
expect 'a strict finding blocks even when listed as kept' '"decision": "block".*cannot be kept.*guard.ts:1' "$(kept_turn 'I left it.\n\nKept findings:\n- guard.ts:1: early return reads better')"
expect 'a strict finding does not block the retried stop' '^$' "$(kept_turn 'I left it.' true)"
expect 'a strict finding blocks once, not every later turn' '^$' "$(kept_turn 'Still there.')"
(cd "$kept_project" && sh "$hook" handoff >/dev/null || true)
expect 'a strict finding fails every handoff' 'Handoff checks failed.*guard.ts:1' "$(cd "$kept_project" && sh "$hook" handoff || true)"
kept_edit guard.ts 'if (ready) {\n    return;\n}\n' >/dev/null
expect 'a fixed strict finding is silent' '^$' "$(kept_turn 'Fixed it.')"
kept_edit zz.ts 'if (late) return;\n' >/dev/null
kept_edit aa.ts "$(for number in $(seq 1 16); do printf '// note %s\\n' "$number"; done)export const noted = true;\n" >/dev/null
expect 'a strict finding past the capped findings list still blocks' '"decision": "block".*cannot be kept.*zz.ts:1' "$(kept_turn 'Still there.')"
rm "$XDG_CONFIG_HOME/agents/style-check"

mkdir -p "$temporary_root/pythons"
printf '#!/bin/sh\n' >"$temporary_root/pythons/python3.12"
chmod +x "$temporary_root/pythons/python3.12"
pick_python='import sys; sys.path.insert(0, sys.argv[1]); sys.version_info = (3, 9, 6); from agent_hooks import check_runner; print(check_runner.linters_python())'
hooks_directory="$repository_root/resources/payload/.agents/hooks"
expect 'an older python3 hands the linters to a newer python3.N on PATH' "^$temporary_root/pythons/python3.12$" "$(PATH="$temporary_root/pythons" "$(command -v python3)" -I -B -c "$pick_python" "$hooks_directory")"
expect 'with no newer Python the style check still runs on python3' '^python3$' "$(PATH="$temporary_root" "$(command -v python3)" -I -B -c "$pick_python" "$hooks_directory")"
expect 'a new enough python3 keeps its own interpreter' '^/' "$(python3 -I -B -c 'import sys; sys.path.insert(0, sys.argv[1]); from agent_hooks import check_runner; print(check_runner.linters_python())' "$hooks_directory")"

check_label='
import subprocess, sys
sys.path.insert(0, sys.argv[1])
from agent_hooks import check_runner
check_runner.run_grouped = lambda command, timeout, **options: subprocess.CompletedProcess(command, 1, "- a.txt:1 finding\n", "")
command = sys.argv[2] or check_runner.STYLE_CHECK_COMMAND
check = check_runner.Check("turn", "*", "*", command)
print(check_runner.run_check(check_runner.Config("", []), ".", check, sys.argv[3:], {}).splitlines()[0])
'
expect 'the style check is named by its script, with a short file list' '^style-check\.py on a\.txt, b\.txt, c\.txt and 2 more:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" '' a.txt b.txt c.txt d.txt e.txt)"
expect 'a configured check is named by the tool it runs' '^pint on a\.php:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" 'files=$(printf "%s\n" $FILES | grep -v x); [ -z "$files" ] || ./vendor/bin/pint $files' a.php)"
expect 'a bare command is named by its first word' '^eslint on a\.ts, b\.ts:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" 'eslint $FILES' a.ts b.ts)"
expect 'a redirect target is not the tool' '^eslint on a\.ts:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" 'eslint $FILES 2>/dev/null' a.ts)"
expect 'an interpreter is named by what it runs' '^artisan on a\.php:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" 'php artisan test tests/Feature' a.php)"
expect 'interpreter options and environment are skipped' '^pest on a\.php:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" 'CACHE_DRIVER=memcached php -d memory_limit=2G ./vendor/bin/pest --compact $FILES' a.php)"
expect 'a script under a variable path is named by its file' '^check\.py on a\.php:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" 'python3 -I "$HOME/.config/agents/phpstan/check.py" $files' a.php)"
expect 'a trailing false is not the tool' '^date on a\.txt:$' "$(python3 -I -B -c "$check_label" "$hooks_directory" 'date +%N; false' a.txt)"

if ((failures > 0)); then
  exit 1
fi

printf 'verify-changes tests passed\n'
