#!/usr/bin/env bash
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
expect 'moved lines are passed to checks as added' 'README.md:1' "$(run_hook edit "$(readme_event moved)")"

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

from agent_hooks import verify_changes


def time_out(command, **options):
    raise subprocess.TimeoutExpired(command, options["timeout"])


verify_changes.subprocess.run = time_out
check = verify_changes.Check(sys.argv[2], "*", "*", "slow-check")
print(verify_changes.run_check(verify_changes.Config("", []), ".", check, ["file.txt"], {}))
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
expect 'a turn names an edited repository outside the working directory' '"decision": "block".*In [^"]*shell-project, python3 on[^"]*elsewhere.ts:1 if without braces' "$(run_hook turn '{"session_id":"shell","cwd":"'"$temporary_root"'"}')"

expect 'a turn outside any repository the session touched is silent' '^$' "$(run_hook turn '{"session_id":"elsewhere","cwd":"'"$temporary_root"'"}')"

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
expect 'a finished subagent'"'"'s repository is checked at the parent'"'"'s turn' '"decision": "block".*In [^"]*helper-project, python3 on[^"]*late.ts:1 if without braces' "$(family_turn)"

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
expect 'a stopped subagent'"'"'s repository is checked at the parent'"'"'s turn' '"decision": "block".*In [^"]*pauser-project, python3 on[^"]*late.ts:1 if without braces' "$(family_turn)"

if ((failures > 0)); then
  exit 1
fi

printf 'verify-changes tests passed\n'
