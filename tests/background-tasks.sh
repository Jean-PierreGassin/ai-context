#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-background-test.XXXXXX")"
readonly temporary_root
started_pids=()

cleanup() {
  if ((${#started_pids[@]} > 0)); then
    kill "${started_pids[@]}" 2>/dev/null || true
  fi

  rm -rf "$temporary_root"
}

trap cleanup EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/verify-changes.sh"
readonly session="session-one"
readonly transcript="$temporary_root/projects/app/$session.jsonl"
readonly subagent_transcript="$temporary_root/projects/app/$session/subagents/agent-one.jsonl"
readonly tasks="$temporary_root/tasks/$session/tasks"
readonly lsof_stub="$temporary_root/lsof-stub"
readonly lsof_calls="$temporary_root/lsof-calls"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"

mkdir -p "$XDG_CONFIG_HOME/agents" "$(dirname "$subagent_transcript")" "$tasks" "$lsof_stub"
: >"$transcript"
: >"$lsof_calls"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >>"%s"\nexec "%s" "$@"\n' "$lsof_calls" "$(command -v lsof)" >"$lsof_stub/lsof"
chmod +x "$lsof_stub/lsof"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

stop() {
  jq -nc --arg session "$session" --arg transcript "$transcript" \
    '{session_id: $session, transcript_path: $transcript, stop_hook_active: false, last_assistant_message: "I started it."}' \
    | sh "$hook" turn
}

launch() {
  local file="$1" task="$2" description="$3"
  local tool_use="toolu_$task" output="$tasks/$task.output"

  jq -nc --arg id "$tool_use" --arg description "$description" \
    '{type: "assistant", message: {role: "assistant", content: [{type: "tool_use", id: $id, name: "Bash", input: {command: "npm run dev", description: $description, run_in_background: true}}]}}' >>"$file"
  jq -nc --arg id "$tool_use" --arg task "$task" --arg output "$output" \
    '{type: "user", message: {role: "user", content: [{tool_use_id: $id, type: "tool_result", content: ("Command running in background with ID: " + $task)}]}, toolUseResult: {stdout: "", stderr: "", interrupted: false, backgroundTaskId: $task, backgroundOutputPath: $output}}' >>"$file"
}

keep_running() {
  local task="$1"

  sleep 60 >"$tasks/$task.output" 2>&1 &
  started_pids+=("$!")
}

keep_listening() {
  local task="$1"

  python3 -c 'import socket, time; s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(); print(s.getsockname()[1], flush=True); time.sleep(60)' >"$tasks/$task.output" 2>&1 &
  started_pids+=("$!")

  while [[ ! -s "$tasks/$task.output" ]]; do
    sleep 0.05
  done
}

notify() {
  local task="$1" status="$2"

  jq -nc --arg task "$task" --arg status "$status" \
    '{type: "user", message: {role: "user", content: ("<task-notification>\n<task-id>" + $task + "</task-id>\n<status>" + $status + "</status>\n</task-notification>")}}' >>"$transcript"
}

notify_waiting() {
  local agent="$1"

  jq -nc --arg agent "$agent" \
    '{type: "queue-operation", operation: "enqueue", content: ("<task-notification>\n<task-id>" + $agent + "</task-id>\n<status>completed</status>\n<summary>Agent \"Review\" is waiting on its own background work</summary>\n</task-notification>")}' >>"$transcript"
}

stop_task() {
  local tool="$1" field="$2" task="$3"

  jq -nc --arg tool "$tool" --arg field "$field" --arg task "$task" \
    '{type: "assistant", message: {role: "assistant", content: [{type: "tool_use", id: ("toolu_stop_" + $task), name: $tool, input: {($field): $task}}]}}' >>"$transcript"
}

expect 'a session without background commands is silent' '^$' "$(stop)"

launch "$transcript" bfinished "Run the test suite"
notify bfinished completed
keep_running bfinished
expect 'a finished background command is silent' '^$' "$(stop)"

launch "$transcript" bexited "Build the assets"
: >"$tasks/bexited.output"
expect 'a background command whose processes exited is silent' '^$' "$(stop)"
PATH="$lsof_stub:$PATH" stop >/dev/null
expect 'a background command whose processes exited is not checked again' '^0$' "$(grep -c bexited "$lsof_calls" || true)"

launch "$transcript" bstopped "Tail the logs"
keep_running bstopped
stop_task TaskStop task_id bstopped
launch "$transcript" bkilled "Watch the files"
keep_running bkilled
stop_task KillShell shell_id bkilled
expect 'a stopped background command is silent' '^$' "$(stop)"

jq -nc --arg output "$tasks/bquoted.output" \
  '{type: "user", message: {role: "user", content: [{tool_use_id: "toolu_grep", type: "tool_result", content: ("{\"backgroundTaskId\":\"bquoted\",\"backgroundOutputPath\":\"" + $output + "\"}")}]}, toolUseResult: {stdout: "", stderr: ""}}' >>"$transcript"
keep_running bquoted
expect 'a launch quoted in command output is silent' '^$' "$(stop)"

launch "$transcript" bserver "Start the dev server"
keep_listening bserver
port="$(head -n 1 "$tasks/bserver.output")"
output="$(stop)"
expect 'a running background command blocks' '"decision": "block".*Start the dev server.*bserver' "$output"
expect 'the block names the listening port' "listening on $port" "$output"
expect 'the block leaves out finished commands' '^0$' "$(printf '%s' "$output" | grep -c -e 'Run the test suite' -e 'Tail the logs' -e bquoted || true)"
expect 'a reported background command is let through' '^$' "$(stop)"

launch "$subagent_transcript" bsubagent "Serve the preview"
keep_running bsubagent
expect 'a running subagent'"'"'s background command is left to it' '^$' "$(stop)"
notify_waiting one
expect 'a subagent waiting on its own background command is left to it' '^$' "$(stop)"
notify one completed
expect 'a notified subagent whose command still runs is left to it' '^$' "$(stop)"

readonly finished_transcript="$temporary_root/projects/app/$session/subagents/agent-two.jsonl"
launch "$finished_transcript" bmeta "Wait for the build"
keep_running bmeta
expect 'a background command of a subagent still working is left to it' '^$' "$(stop)"
printf '{"agentType":"general-purpose","finished":true}' >"${finished_transcript%.jsonl}.meta.json"
expect 'a finished subagent whose command still runs is left to it' '^$' "$(stop)"

readonly returned_transcript="$temporary_root/projects/app/$session/subagents/agent-three.jsonl"
launch "$returned_transcript" breturned "Poll the queue"
keep_running breturned
expect 'a background command of a subagent that has not returned is left to it' '^$' "$(stop)"
jq -nc '{type: "user", message: {role: "user", content: [{tool_use_id: "toolu_agent", type: "tool_result", content: "report"}]}, toolUseResult: {agentId: "three", status: "completed"}}' >>"$transcript"
expect 'a returned subagent whose command still runs is left to it' '^$' "$(stop)"

launch "$transcript" blate "Serve the docs"
keep_running blate
expect 'the parent'"'"'s own command still blocks beside paused subagents' '"decision": "block".*Serve the docs' "$(stop)"

if ((failures > 0)); then
  exit 1
fi

printf 'background-tasks tests passed\n'
