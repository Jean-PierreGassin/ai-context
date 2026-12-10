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
export XDG_CACHE_HOME="$temporary_root/cache"
export AGENTS_LINTERS=off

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
  local message="${1:-I started it.}"

  jq -nc --arg session "$session" --arg transcript "$transcript" --arg message "$message" \
    '{session_id: $session, transcript_path: $transcript, stop_hook_active: false, last_assistant_message: $message}' \
    | sh "$hook" turn
}

launch() {
  local file="$1" task="$2" description="$3" command="${4:-npm run dev}"
  local tool_use="toolu_$task" output="$tasks/$task.output"

  jq -nc --arg id "$tool_use" --arg description "$description" --arg command "$command" \
    '{type: "assistant", message: {role: "assistant", content: [{type: "tool_use", id: $id, name: "Bash", input: {command: $command, description: $description, run_in_background: true}}]}}' >>"$file"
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
    '{type: "queue-operation", operation: "enqueue", content: ("<task-notification>\n<task-id>" + $agent + "</task-id>\n<status>completed</status>\n<summary>Agent \"Review\" has paused until its commands finish</summary>\n</task-notification>")}' >>"$transcript"
}

returned() {
  local agent="$1" status="$2" text="$3"

  jq -nc --arg agent "$agent" --arg status "$status" --arg text "$text" \
    '{type: "user", message: {role: "user", content: [{tool_use_id: ("toolu_agent_" + $agent), type: "tool_result", content: [{type: "text", text: $text}]}]}, toolUseResult: {agentId: $agent, status: $status}}' >>"$transcript"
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
stop_task TaskStop task_id one
expect 'a background command a stopped subagent left running blocks' '"decision": "block".*Serve the preview' "$(stop)"
expect 'a subagent'"'"'s leftover command is reported once' '^$' "$(stop)"

readonly finished_transcript="$temporary_root/projects/app/$session/subagents/agent-two.jsonl"
launch "$finished_transcript" bmeta "Wait for the build"
keep_running bmeta
expect 'a background command of a subagent still working is left to it' '^$' "$(stop)"
printf '{"agentType":"general-purpose","finished":true}' >"${finished_transcript%.jsonl}.meta.json"
expect 'a finished subagent whose command still runs is left to it' '^$' "$(stop)"
notify two failed
expect 'a background command a failed subagent left running blocks' '"decision": "block".*Wait for the build' "$(stop)"

readonly returned_transcript="$temporary_root/projects/app/$session/subagents/agent-three.jsonl"
launch "$returned_transcript" breturned "Poll the queue"
keep_running breturned
expect 'a background command of a subagent that has not returned is left to it' '^$' "$(stop)"
returned three completed 'This agent has not reported yet: it is waiting on its own background work.'
expect 'a subagent that returned waiting on its own background command is left to it' '^$' "$(stop)"
returned three completed 'report'
expect 'a returned subagent whose command still runs is left to it' '^$' "$(stop)"

readonly paused_transcript="$temporary_root/projects/app/$session/subagents/agent-four.jsonl"
launch "$paused_transcript" bpaused "Index the docs"
keep_running bpaused
notify_waiting four
printf '{"agentType":"general-purpose","finished":true}' >"${paused_transcript%.jsonl}.meta.json"
expect 'a paused subagent whose turn has finished is left to it' '^$' "$(stop)"
stop_task TaskStop task_id four
expect 'a background command a subagent stopped while paused left running blocks' '"decision": "block".*Index the docs' "$(stop)"

readonly killed_transcript="$temporary_root/projects/app/$session/subagents/agent-five.jsonl"
launch "$killed_transcript" bkilledagent "Watch the queue"
keep_running bkilledagent
notify_waiting five
notify five killed
expect 'a background command a killed subagent left running blocks' '"decision": "block".*Watch the queue' "$(stop)"

readonly resumed_transcript="$temporary_root/projects/app/$session/subagents/agent-eight.jsonl"
: >"$resumed_transcript"
notify eight stopped
jq -nc '{type: "user", message: {role: "user", content: [{tool_use_id: "toolu_resume_eight", type: "tool_result", content: "Resuming agent eight"}]}, toolUseResult: {success: true, resumedAgentId: "eight"}}' >>"$transcript"
launch "$resumed_transcript" bresumed "Rerun the suite"
keep_running bresumed
expect 'a background command of a subagent resumed after a stop is left to it' '^$' "$(stop)"
stop_task TaskStop task_id eight
expect 'a background command a resumed subagent left running blocks once it stops again' '"decision": "block".*Rerun the suite' "$(stop)"

launch "$transcript" bnamed "Run the full suite" "vite --port 5173"
keep_running bnamed
expect 'a running command the reply names by its task id is left alone' '^$' "$(stop 'The suite (task bnamed) keeps going; I check it next.')"
expect 'a running command the reply names by its description is left alone' '^$' "$(stop 'I wait for run the full suite to end.')"
expect 'a running command the reply names by its program is left alone' '^$' "$(stop 'The vite dev server is still running in the background.')"
expect 'a reply that waits on the user does not cover a running command' '"decision": "block".*Run the full suite' "$(stop 'Waiting for your approval.')"

launch "$transcript" bunnamed "Build the bundle"
keep_running bunnamed
expect 'a background phrase that names no command does not cover one' '"decision": "block".*Build the bundle' "$(stop 'The checks are running in the background, and I report when they finish.')"

launch "$transcript" bother "Watch the logs"
keep_running bother
expect 'a background phrase naming another command does not cover this one' '"decision": "block".*Watch the logs' "$(stop 'Run the full suite keeps running in the background. I made the change to the logs.')"

launch "$transcript" bwatch "Watch the tests" "npm test -- --watch"
keep_running bwatch
expect 'a program another running command shares does not cover this one' '"decision": "block".*Watch the tests' "$(stop 'The npm dev server is still running in the background.')"

launch "$transcript" bprwatcher "Watch PR 12" "python3 /home/someone/.agents/skills/watch-pr/scripts/watch-prs.py example/app#12 --until-green"
keep_running bprwatcher
launch "$transcript" breviewserver "Open the diff for review" "plannotator review"
keep_running breviewserver
launch "$transcript" bsessionwatcher "Wait on repository sessions" "python3 /home/someone/.agents/skills/orchestrate/scripts/watch-sessions.py --timeout 1800"
keep_running bsessionwatcher
expect 'the pull request watcher, session watcher and a review server are left running' '^$' "$(stop)"

launch "$transcript" blate "Serve the docs"
keep_running blate
expect 'the parent'"'"'s own command still blocks' '"decision": "block".*Serve the docs' "$(stop)"

: >"$lsof_calls"
PATH="$lsof_stub:$PATH" stop >/dev/null
expect 'a stop looks up the holders of the commands'"'"' output once' '^1$' "$(grep -c '^-F pcn' "$lsof_calls" || true)"

readonly background_state="$XDG_STATE_HOME/agents/verify-changes/$session-background.json"

pass_time() {
  local minutes="$1" updated="$temporary_root/background-state"

  jq --argjson seconds "$((minutes * 60))" 'walk(if type == "object" and (.since | type) == "number" then .since -= $seconds else . end)' "$background_state" >"$updated"
  mv "$updated" "$background_state"
}

readonly lingering_transcript="$temporary_root/projects/app/$session/subagents/agent-six.jsonl"
launch "$lingering_transcript" blinger "Run the preview server"
keep_running blinger
notify_waiting six
expect 'a paused subagent'"'"'s command is left to it' '^$' "$(stop)"
pass_time 31
expect 'a paused subagent'"'"'s command running for over 30 minutes is left to it' '^$' "$(stop)"
pass_time 600
expect 'a paused subagent'"'"'s command running for hours is left to it' '^$' "$(stop)"

if ((failures > 0)); then
  exit 1
fi

printf 'background-tasks tests passed\n'
