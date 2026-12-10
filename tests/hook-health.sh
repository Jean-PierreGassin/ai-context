#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-hook-health-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hooks="$repository_root/resources/payload/.agents/hooks"
readonly crashing="$temporary_root/crashing-hooks"
readonly hanging="$temporary_root/hanging-hooks"
readonly project="$temporary_root/project"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"
export XDG_CONFIG_HOME="$temporary_root/config"
readonly log="$XDG_STATE_HOME/agents/hook-health/runs.jsonl"

mkdir -p "$project/.claude" "$XDG_CONFIG_HOME"
git -C "$project" init -q
cp -R "$hooks" "$crashing"
cp -R "$hooks" "$hanging"
printf 'def main(arguments):\n    raise KeyError("missing")\n' >"$crashing/agent_hooks/watch_pr.py"
printf 'import os\nimport time\n\n\ndef main(arguments):\n    time.sleep(float(os.environ["HANG_SECONDS"]))\n' >"$hanging/agent_hooks/watch_pr.py"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

bash_event() {
  jq -nc --arg session "$1" --arg command "$2" --arg cwd "$project" --arg event "${3:-PostToolUse}" \
    '{session_id: $session, hook_event_name: $event, cwd: $cwd, tool_input: {command: $command}, tool_response: {stdout: "", stderr: ""}}'
}

last_run() {
  tail -n 1 "$log"
}

crash_output="$(bash_event one 'git push' | sh "$crashing/watch-pr.sh")"
expect 'a crash is reported to the user' '"systemMessage": "The watch-pr check crashed \(KeyError\); it did not run' "$crash_output"
expect 'a crash is reported to the agent' '"hookEventName": "PostToolUse", "additionalContext": "The watch-pr check crashed' "$crash_output"
expect 'a crash is logged with its exception type' '"outcome":"crashed".*"error":"KeyError"' "$(jq -c . <<<"$(last_run)")"
expect 'a crash run carries hook, session and repository' '^true$' \
  "$(last_run | jq --arg project "$project" '.hook == "watch-pr" and .session == "one" and .repository == $project and (.duration_ms | type) == "number" and (.time | test("Z$"))')"
expect 'a second crash in the session is not reported again' '^$' "$(bash_event one 'git push' | sh "$crashing/watch-pr.sh")"
expect 'a crash in another session is reported there' 'crashed \(KeyError\)' "$(bash_event two 'git push' | sh "$crashing/watch-pr.sh")"
expect 'a crashing hook exits cleanly' '^0$' "$(
  bash_event one 'git push' | sh "$crashing/watch-pr.sh" >/dev/null
  printf '%s' "$?"
)"

expect 'a passing run is silent' '^$' "$(bash_event one 'git status' | sh "$hooks/block-no-verify.sh")"
expect 'a passing run is logged' '"hook":"block-no-verify".*"outcome":"pass"' "$(last_run)"
expect 'a denied command still denies' '"permissionDecision": "deny"' "$(bash_event one 'git commit --no-verify -m x' | sh "$hooks/block-no-verify.sh")"
expect 'a denied command is logged as blocked' '"outcome":"blocked"' "$(last_run)"

expect 'the no-verify guard blocks when it cannot run at all' '^"block"$' \
  "$(jq '.hooks.PreToolUse[].hooks[] | select(.command | test("block-no-verify")) | .onFailure' "$repository_root/resources/payload/.claude/settings.json")"
unreadable_output="$(printf 'not json, but git commit --no-verify' | sh "$hooks/block-no-verify.sh")"
expect 'the no-verify guard blocks what it cannot read' '"permissionDecision": "deny".*could not check this command \(JSONDecodeError\)' "$unreadable_output"
expect 'the unreadable command is logged as a crash' '"outcome":"crashed".*"error":"JSONDecodeError"' "$(last_run)"

readonly running="$XDG_STATE_HOME/agents/hook-health/running"

wait_for_marker() {
  for _ in $(seq 50); do
    [[ -n "$(ls -A "$running" 2>/dev/null)" ]] && return
    sleep 0.1
  done
}

bash_event three 'git push' | HANG_SECONDS=30 sh "$hanging/watch-pr.sh" >/dev/null 2>&1 &
wait_for_marker
hanging_hook="$(ls "$running")"
kill -KILL "${hanging_hook%.json}"
wait 2>/dev/null || true
timeout_output="$(bash_event three 'git status' PreToolUse | sh "$hooks/block-no-verify.sh")"
expect 'a killed run is reported by the next run' '"systemMessage": "The watch-pr check that started at [0-9T:Z-]+ did not finish' "$timeout_output"
expect 'a killed run is reported to the agent' '"hookEventName": "PreToolUse", "additionalContext": "The watch-pr check that started at [0-9T:Z-]+ did not finish' "$timeout_output"
expect 'a killed run is logged as timed out' '^1$' "$(jq -c 'select(.outcome == "timed out" and .hook == "watch-pr" and .session == "three")' "$log" | wc -l | tr -d ' ')"
expect 'a reaped run is not reported again' '^$' "$(bash_event three 'git status' | sh "$hooks/block-no-verify.sh")"

bash_event four 'git push' | HANG_SECONDS=1 sh "$hanging/watch-pr.sh" >/dev/null 2>&1 &
launcher=$!
wait_for_marker
kill -KILL "$launcher"
wait "$launcher" 2>/dev/null || true
sleep 1.5
expect 'a run that outlives its caller is reported' 'The watch-pr check that started at [0-9T:Z-]+ did not finish' "$(bash_event four 'git status' | sh "$hooks/block-no-verify.sh")"
expect 'a run that outlives its caller is logged as timed out' '^1$' "$(jq -c 'select(.outcome == "timed out" and .session == "four")' "$log" | wc -l | tr -d ' ')"
expect 'no run is left marked as running' '^$' "$(ls -A "$running")"

python3 -c 'import sys; open(sys.argv[1], "a").write("x" * 6 * 1024 * 1024 + "\n")' "$log"
bash_event one 'git status' | sh "$hooks/block-no-verify.sh" >/dev/null
expect 'a full log is rotated' '^1$' "$(wc -l <"$log" | tr -d ' ')"
expect 'the rotated log is kept once' '^runs.1.jsonl runs.jsonl$' "$(cd "$XDG_STATE_HOME/agents/hook-health" && echo runs*)"

expect 'handoff still runs without an event' 'Handoff checks' "$(cd "$project" && sh "$hooks/verify-changes.sh" handoff </dev/null || true)"

bash_event five 'ls -la' | sh "$hooks/block-no-verify.sh" >/dev/null
expect 'a command the no-verify guard ignores is logged as skipped' '^true$' \
  "$(last_run | jq --arg project "$project" '.hook == "block-no-verify" and .outcome == "skipped" and .session == "five" and .repository == $project and (.time | test("Z$"))')"
bash_event five 'git status' | sh "$hooks/watch-pr.sh" >/dev/null
expect 'a command watch-pr ignores is logged as skipped' '"hook":"watch-pr".*"outcome":"skipped"' "$(last_run)"
large_event="$temporary_root/large-event.json"
python3 -c 'import json, sys; json.dump({"session_id": "large", "cwd": sys.argv[1], "tool_input": {"command": "ls " + "x" * 1024 * 1024}}, sys.stdout)' "$project" >"$large_event"
large_ms="$(python3 -c '
import subprocess, sys, time
started = time.monotonic()
try:
    subprocess.run(["sh", sys.argv[1]], stdin=open(sys.argv[2]), stdout=subprocess.DEVNULL, timeout=5, check=False)
except subprocess.TimeoutExpired:
    print("timeout")
else:
    print(round((time.monotonic() - started) * 1000))
' "$hooks/block-no-verify.sh" "$large_event")"
expect 'a skipped run on a 1 MB event finishes within a second' '^[0-9]{1,3}$' "$large_ms"
expect 'a skipped run on a 1 MB event is logged with its session and cwd' '^true$' \
  "$(last_run | jq --arg project "$project" '.session == "large" and .repository == $project and .outcome == "skipped"')"
printf '%s' '{"session_id":"nine","cwd":"/work/a: b","tool_input":{"command":"ls \"cwd\":\"/elsewhere\""}}' | sh "$hooks/block-no-verify.sh"
expect 'a skipped run logs the event'"'"'s own cwd, colon and all' '^"/work/a: b"$' "$(last_run | jq -c .repository)"
if command -v dash >/dev/null 2>&1; then
  printf '%s' '{"session_id":"eight","cwd":"/work/a \"b\"","tool_input":{"command":"ls"}}' | dash "$hooks/block-no-verify.sh"
  expect 'a skipped run logged by dash with an escaped path is valid JSON' '"session":"eight"' "$(last_run | jq -c . 2>&1)"
fi

for wrapper in block-no-verify watch-pr; do
  (cd "$hooks" && bash_event ten 'ls' | sh "$wrapper.sh" >/dev/null 2>&1) || true
  expect "$wrapper run by its bare file name logs its skip" "\"hook\":\"$wrapper\".*\"session\":\"ten\".*\"outcome\":\"skipped\"" "$(last_run)"
done

readonly laravel="$temporary_root/laravel"
mkdir -p "$laravel/database/migrations"
: >"$laravel/artisan"
: >"$laravel/database/migrations/2024_01_01_000000_create_orders_table.php"

migration_event() {
  jq -nc --arg session "$1" --arg path "$2" --arg cwd "$laravel" '{session_id: $session, cwd: $cwd, tool_input: {file_path: $path}}'
}

expect 'a new migration is still refused' '"permissionDecision": "deny"' \
  "$(migration_event six "$laravel/database/migrations/2025_01_01_000000_create_items_table.php" | bash "$hooks/migration-generator.sh" claude "$laravel")"
expect 'a refused migration is logged as blocked' '"hook":"migration-generator","session":"six","repository":"[^"]*laravel".*"outcome":"blocked"' "$(last_run)"
migration_event six "$laravel/database/migrations/2024_01_01_000000_create_orders_table.php" | bash "$hooks/migration-generator.sh" claude "$laravel" >/dev/null
expect 'an edit to an existing migration is logged as a pass' '"hook":"migration-generator".*"outcome":"pass"' "$(last_run)"
migration_event six "$project/notes.md" | bash "$hooks/migration-generator.sh" claude "$project" >/dev/null
expect 'a project without migrations is logged as skipped' '"hook":"migration-generator".*"outcome":"skipped"' "$(last_run)"
jq -nc --arg cwd "$laravel" '{session_id: "six", cwd: $cwd, tool_name: "apply_patch", tool_input: {command: "*** Begin Patch\n*** Add File: app/Models/Item.php\n+<?php\n*** End Patch"}}' \
  | bash "$hooks/migration-generator.sh" codex "$laravel" >/dev/null
expect 'a Codex patch that adds no migration is logged as skipped' '"hook":"migration-generator".*"outcome":"skipped"' "$(last_run)"
(cd "$hooks" && migration_event ten "$project/notes.md" | bash migration-generator.sh claude "$project" >/dev/null 2>&1) || true
expect 'migration-generator run by its bare file name logs its run' '"hook":"migration-generator".*"session":"ten"' "$(last_run)"

cat >"$project/.claude/settings.json" <<'EOF'
{"hooks":{
  "PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"sh \"$CLAUDE_PROJECT_DIR/.agents/hooks/block-no-verify.sh\""},{"type":"command","command":"sh \"$CLAUDE_PROJECT_DIR/.agents/hooks/merge-gate.sh\""}]},
    {"matcher":"Write","hooks":[{"type":"command","command":"bash \"$CLAUDE_PROJECT_DIR/.agents/hooks/migration-generator.sh\" claude \"$CLAUDE_PROJECT_DIR\"","if":"Write(**/database/migrations/**)"}]}],
  "Stop":[{"matcher":"","hooks":[{"type":"command","command":"sh \"$CLAUDE_PROJECT_DIR/.agents/hooks/verify-changes.sh\" turn"}]}]}}
EOF

readonly skip_state="$temporary_root/skip-state"
bash_event six 'ls' | XDG_STATE_HOME="$skip_state" sh "$hooks/block-no-verify.sh" >/dev/null
skip_status="$(cd "$project" && XDG_STATE_HOME="$skip_state" HOME="$temporary_root/home" "$repository_root/bin/ai-context" hooks status)"
expect 'a hook that only skipped commands has still run' 'block-no-verify +1 +1 +1 ' "$skip_status"
expect 'a hook that only skipped commands is not reported as silent' '^0$' "$(grep -c 'No runs.*block-no-verify' <<<"$skip_status" || true)"
expect 'a conditional hook with no runs is not reported as silent' '^0$' "$(grep -c 'No runs in the last 7 days: .*migration-generator' <<<"$skip_status" || true)"
expect 'a conditional hook with no runs is listed as conditional' 'No runs in the last 7 days, but these run only when their condition matches: migration-generator' "$skip_status"
expect 'a hook never reached is reported as silent' 'No runs in the last 7 days: merge-gate' "$skip_status"

bash_event seven 'gh pr merge 1' | XDG_STATE_HOME="$skip_state" CLAUDE_CODE_ENTRYPOINT=cli sh "$hooks/merge-gate.sh" >/dev/null
reached_status="$(cd "$project" && XDG_STATE_HOME="$skip_state" HOME="$temporary_root/home" "$repository_root/bin/ai-context" hooks status)"
expect 'a hook that exits before logging is not reported as silent' '^0$' "$(grep -c 'No runs in the last 7 days: .*merge-gate' <<<"$reached_status" || true)"
expect 'a hook that exits before logging is listed as reached' 'Reached in the last 7 days but exited before logging a run: merge-gate' "$reached_status"
expect 'a reached hook adds no log line' '^1$' "$(wc -l <"$skip_state/agents/hook-health/runs.jsonl" | tr -d ' ')"

status_output="$(cd "$project" && HOME="$temporary_root/home" "$repository_root/bin/ai-context" hooks status)"
expect 'status lists each logged hook' 'watch-pr +[0-9]+ +[0-9]+ +2 +4 +2 ' "$status_output"
expect 'status shows durations' 'block-no-verify( +[0-9]+){9}' "$status_output"
expect 'status lists the migration hook' 'migration-generator +5 +5 +3 +0 +0 +1 +0 ' "$status_output"
expect 'status names configured hooks with no runs' 'No runs in the last 7 days: merge-gate, verify-changes turn' "$status_output"
expect 'status logs every configured hook' '^0$' "$(grep -c 'Not logged' <<<"$status_output" || true)"
expect 'status has a help topic' 'hooks status' "$("$repository_root/bin/ai-context" help hooks)"

readonly no_python="$temporary_root/no-python"
mkdir -p "$no_python"
for tool in sh cat dirname; do
  ln -s "$(command -v "$tool")" "$no_python/$tool"
done
expect 'a missing interpreter is reported by watch-pr' '"systemMessage": "The watch-pr check did not run: python3 was not found' \
  "$(bash_event one 'git push' | PATH="$no_python" sh "$hooks/watch-pr.sh")"
expect 'a missing interpreter is reported by verify-changes' '"systemMessage": "The verify-changes check did not run: python3 was not found' \
  "$(bash_event one 'git status' | PATH="$no_python" sh "$hooks/verify-changes.sh" edit)"

readonly release="$temporary_root/release"
mkdir -p "$release"
cp -R "$repository_root/bin" "$repository_root/scripts" "$repository_root/resources" "$release/"
find "$release" -name __pycache__ -prune -exec rm -rf {} +
(cd "$project" && HOME="$temporary_root/home" "$release/bin/ai-context" hooks status >/dev/null)
expect 'status leaves no bytecode in the payload' '^$' "$(find "$release" -name __pycache__)"

readonly installed="$temporary_root/installed/.agents"
mkdir -p "$installed"
cp -R "$repository_root/resources/payload/.agents/hooks" "$repository_root/resources/payload/.agents/checks" "$installed/"
find "$installed" -name __pycache__ -prune -exec rm -rf {} +
printf 'if (x) return;\n' >"$project/edited.ts"
jq -nc --arg path "$project/edited.ts" --arg cwd "$project" '{session_id: "seven", cwd: $cwd, tool_input: {file_path: $path}}' \
  | sh "$installed/hooks/verify-changes.sh" edit >/dev/null
expect 'checks run by a hook write no bytecode beside them' '^$' "$(find "$installed" -name __pycache__)"

sh -c 'exit 0' &
dead_pid=$!
wait "$dead_pid" || true

plant_marker() {
  local name="$1" hook="$2" session="$3" age_seconds="$4"

  jq -nc --arg hook "$hook" --arg session "$session" --argjson started "$(($(date +%s) - age_seconds))" --argjson pid "$dead_pid" \
    '{hook: $hook, session: $session, repository: "/work/app", started: $started, pid: $pid}' >"$running/$name.json"
}

plant_marker alpha alpha-check alpha 0
plant_marker beta beta-check beta 0
plant_marker gamma gamma-check gamma $((2 * 24 * 60 * 60))
alpha_output="$(bash_event alpha 'git status' | sh "$hooks/block-no-verify.sh")"
expect 'a session is told of its own unfinished run' 'The alpha-check check that started' "$alpha_output"
expect 'a session is not told of another session'"'"'s unfinished run' '^0$' "$(grep -c -e beta-check -e gamma-check <<<"$alpha_output" || true)"
expect 'another session'"'"'s recent marker is kept for it' '^beta.json$' "$(ls "$running")"
expect 'another session'"'"'s marker older than a day is logged as timed out' '^1$' "$(jq -c 'select(.outcome == "timed out" and .session == "gamma")' "$log" | wc -l | tr -d ' ')"
expect 'the other session is told when it runs a hook' 'The beta-check check that started' "$(bash_event beta 'git status' | sh "$hooks/block-no-verify.sh")"

plant_marker delta delta-check delta 0
stop_output="$(jq -nc --arg cwd "$project" '{session_id: "delta", cwd: $cwd, stop_hook_active: false}' | sh "$hooks/verify-changes.sh" turn)"
expect 'a notice on Stop reaches the user' '"systemMessage": ".*The delta-check check that started' "$stop_output"
expect 'a notice on Stop gives the model no extra turn' '^0$' "$(grep -c additionalContext <<<"$stop_output" || true)"
expect 'a turn run logs how long each stage took' '"hook":"verify-changes turn".*"stages":\{"configured checks":[0-9]+,"background":[0-9]+,"style":[0-9]+,"completion":[0-9]+\}' "$(grep -F '"hook":"verify-changes turn"' "$log" | tail -n 1)"

if ((failures > 0)); then
  exit 1
fi

printf 'hook health tests passed\n'
