#!/usr/bin/env bash
# shellcheck disable=SC2016 # commands under test hold literal shell expansions
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-shell-reads-test.XXXXXX")"
temporary_root="$(cd -- "$temporary_root" && pwd -P)"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/shell-reads.sh"
readonly project="$temporary_root/project"
readonly outside="$temporary_root/outside"
export XDG_STATE_HOME="$temporary_root/state"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com

: >"$GIT_CONFIG_GLOBAL"
mkdir -p "$project/src" "$project/docs" "$outside"
git init -q -b main "$project"
printf '*.log\n' >"$project/.gitignore"

for name in app first second known written relative piped quiet other agent redirected heredoc edited grepped listed substituted multiline quoted; do
  printf 'line\n' >"$project/src/$name.py"
done

git -C "$project" add .
git -C "$project" commit -q -m start
printf 'log\n' >"$project/build.log"
printf 'draft\n' >"$project/untracked.txt"
printf 'scratch\n' >"$outside/scratch.py"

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
  local command="$1" session="${2:-main}" agent="${3:-}" output="${4:-}"

  jq -nc --arg cwd "$project" --arg command "$command" --arg session "$session" --arg agent "$agent" --arg output "$output" \
    '{session_id: $session, cwd: $cwd, hook_event_name: "PostToolUse", tool_name: "Bash", tool_input: {command: $command}, tool_response: {stdout: $output, stderr: ""}}
      + (if $agent == "" then {} else {agent_id: $agent} end)' \
    | sh "$hook"
}

open_event() {
  local tool="$1" path="$2"

  jq -nc --arg cwd "$project" --arg tool "$tool" --arg path "$path" \
    '{session_id: "main", cwd: $cwd, hook_event_name: "PostToolUse", tool_name: $tool, tool_input: {file_path: $path}, tool_response: {}}' \
    | sh "$hook"
}

readonly not_read_error='File has not been read yet. Read it first before writing to it.'

edit_failure() {
  local path="$1" error="${2:-$not_read_error}" session="${3:-main}" agent="${4:-}" tool="${5:-Edit}"

  jq -nc --arg cwd "$project" --arg path "$path" --arg error "$error" --arg session "$session" --arg agent "$agent" --arg tool "$tool" \
    '{session_id: $session, cwd: $cwd, hook_event_name: "PostToolUseFailure", tool_name: $tool, tool_input: {file_path: $path}, error: $error}
      + (if $agent == "" then {} else {agent_id: $agent} end)' \
    | sh "$hook"
}

read_then_edit() {
  local command="$1" path="$2" session="${3:-main}" agent="${4:-}"

  printf 'read:[%s] ' "$(bash_event "$command" "$session" "$agent")"
  edit_failure "$path" "$not_read_error" "$session" "$agent"
}

hint_for() {
  printf '^read:\\[\\] .*"hookEventName": "PostToolUseFailure".*You read %s in the shell, which does not count as opening it: open it with Read, then edit it' "$1"
}

silent_read() {
  printf '^read:\\[\\] $'
}

expect 'a cat stays silent until an edit of that file fails' "$(hint_for "$project/src/app.py")" "$(read_then_edit 'cat src/app.py' "$project/src/app.py")"
expect 'the hint is given once per file' '^$' "$(edit_failure "$project/src/app.py")"
expect 'a sed print is recorded' "$(hint_for "$project/src/first.py")" "$(read_then_edit 'sed -n 1,20p src/first.py' "$project/src/first.py")"
expect 'a head with a count is recorded' "$(hint_for "$project/src/second.py")" "$(read_then_edit "head -n 5 $project/src/second.py" "$project/src/second.py")"
expect 'a read after cd resolves the path' "$(hint_for "$project/src/relative.py")" "$(read_then_edit 'cd docs && tail -3 ../src/relative.py' "$project/src/relative.py")"
expect 'a read piped onward is recorded' "$(hint_for "$project/src/piped.py")" "$(read_then_edit 'cat -n src/piped.py | head -20' "$project/src/piped.py")"
expect 'a read with errors discarded is recorded' "$(hint_for "$project/src/quiet.py")" "$(read_then_edit 'nl src/quiet.py 2>/dev/null' "$project/src/quiet.py")"
expect 'a read after a semicolon is recorded' "$(hint_for "$project/src/listed.py")" "$(read_then_edit 'ls src;sed -n 2,4p src/listed.py' "$project/src/listed.py")"
expect 'a read in a substitution is recorded' "$(hint_for "$project/src/substituted.py")" "$(read_then_edit 'body=$(cat src/substituted.py)' "$project/src/substituted.py")"
expect 'a quoted > is a file operand, not a redirect' "$(hint_for "$project/src/quoted.py")" "$(read_then_edit "cat src/quoted.py '>' copy.py" "$project/src/quoted.py")"
expect 'a read on a later line is recorded' "$(hint_for "$project/src/multiline.py")" "$(read_then_edit "$(printf 'ls\n  head -5 src/multiline.py')" "$project/src/multiline.py")"
expect 'a failed Write gets the hint too' "$(hint_for "$project/src/written.py")" \
  "$(printf 'read:[%s] ' "$(bash_event 'sed -n 1p src/written.py')")$(edit_failure "$project/src/written.py" "$not_read_error" main '' Write)"

expect 'another session has its own record' "$(silent_read)" "$(read_then_edit 'ls' "$project/src/agent.py" other)"
expect 'a subagent has its own record' "$(hint_for "$project/src/agent.py")" "$(read_then_edit 'cat src/agent.py' "$project/src/agent.py" main helper)"
expect 'the subagent read does not cover the main agent' "$(silent_read)" "$(read_then_edit 'ls' "$project/src/agent.py")"

expect 'a failed edit of a file never read in the shell is silent' "$(silent_read)" "$(read_then_edit 'ls' "$project/src/known.py")"
expect 'another edit error is silent' '^$' "$(bash_event 'cat src/other.py')$(edit_failure "$project/src/other.py" 'String to replace not found in file.')"
expect 'an untracked file is silent' "$(silent_read)" "$(read_then_edit 'cat untracked.txt' "$project/untracked.txt")"
expect 'an ignored log is silent' "$(silent_read)" "$(read_then_edit 'tail -n 50 build.log' "$project/build.log")"
expect 'a file outside a repository is silent' "$(silent_read)" "$(read_then_edit "cat $outside/scratch.py" "$outside/scratch.py")"
expect 'an in-place sed is not a read' "$(silent_read)" "$(read_then_edit "sed -i '' 's/a/b/' src/edited.py" "$project/src/edited.py")"
expect 'a sed script is not taken for a file' "$(silent_read)" "$(read_then_edit 'sed -n src/heredoc.py' "$project/src/heredoc.py")"
expect 'a redirect into a file is not a read' "$(silent_read)" "$(read_then_edit 'cat src/redirected.py > copy.py' "$project/src/redirected.py")"
expect 'a grep is not a read' "$(silent_read)" "$(read_then_edit 'grep -n line src/grepped.py' "$project/src/grepped.py")"
expect 'a directory is silent' '^$' "$(bash_event 'cat src')"
expect 'an unexpanded variable is silent' '^$' "$(bash_event 'cat "$UNSET_SHELL_READS_DIR/src/other.py"')"
expect 'recording a Read prints nothing' '^$' "$(open_event Read "$project/src/known.py")"
expect 'output mentioning cat is silent' '^$' "$(bash_event 'echo pets' main '' 'the cat sat; sed and head')"

if ((failures > 0)); then
  exit 1
fi

printf 'shell-reads tests passed\n'
