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

note_for() {
  printf 'To edit %s, open it with Read first; a shell read doesn.t count' "$1"
}

expect 'a cat of a tracked file adds a note' \
  "\"hookEventName\": \"PostToolUse\".*$(note_for "$project/src/app.py")" "$(bash_event 'cat src/app.py')"
expect 'the same file is noted once a session' '^$' "$(bash_event 'cat src/app.py')"
expect 'a sed print adds a note' "$(note_for "$project/src/first.py")" "$(bash_event 'sed -n 1,20p src/first.py')"
expect 'a head with a count adds a note' "$(note_for "$project/src/second.py")" "$(bash_event "head -n 5 $project/src/second.py")"
expect 'a read after cd resolves the path' "$(note_for "$project/src/relative.py")" "$(bash_event 'cd docs && tail -3 ../src/relative.py')"
expect 'a read piped onward adds a note' "$(note_for "$project/src/piped.py")" "$(bash_event 'cat -n src/piped.py | head -20')"
expect 'a read with errors discarded adds a note' "$(note_for "$project/src/quiet.py")" "$(bash_event 'nl src/quiet.py 2>/dev/null')"
expect 'a read after a semicolon adds a note' "$(note_for "$project/src/listed.py")" "$(bash_event 'ls src;sed -n 2,4p src/listed.py')"
expect 'a read in a substitution adds a note' "$(note_for "$project/src/substituted.py")" "$(bash_event 'body=$(cat src/substituted.py)')"
expect 'a quoted > is a file operand, not a redirect' "$(note_for "$project/src/quoted.py")" "$(bash_event "cat src/quoted.py '>' copy.py")"
expect 'a read on a later line adds a note' "$(note_for "$project/src/multiline.py")" "$(bash_event "$(printf 'ls\n  head -5 src/multiline.py')")"

open_event Read "$project/src/known.py"
expect 'a file opened with Read is not noted' '^$' "$(bash_event 'cat src/known.py')"
expect 'recording a Read prints nothing' '^$' "$(open_event Read "$project/src/known.py")"
open_event Write "$project/src/written.py"
expect 'a file written with Write is not noted' '^$' "$(bash_event 'sed -n 1p src/written.py')"

expect 'another session gets its own note' "$(note_for "$project/src/app.py")" "$(bash_event 'cat src/app.py' other)"
expect 'a subagent gets its own note' "$(note_for "$project/src/agent.py")" "$(bash_event 'cat src/agent.py' main helper)"
expect 'the subagent note does not cover the main agent' "$(note_for "$project/src/agent.py")" "$(bash_event 'cat src/agent.py')"

expect 'an untracked file is silent' '^$' "$(bash_event 'cat untracked.txt')"
expect 'an ignored log is silent' '^$' "$(bash_event 'tail -n 50 build.log')"
expect 'a file outside a repository is silent' '^$' "$(bash_event "cat $outside/scratch.py")"
expect 'an in-place sed is silent' '^$' "$(bash_event "sed -i '' 's/a/b/' src/edited.py")"
expect 'a sed script is not taken for a file' '^$' "$(bash_event 'sed -n src/other.py')"
expect 'a redirect into a file is silent' '^$' "$(bash_event 'cat src/redirected.py > copy.py')"
expect 'a heredoc write is silent' '^$' "$(bash_event "$(printf 'cat > src/heredoc.py <<EOF\nx\nEOF')")"
expect 'a grep is silent' '^$' "$(bash_event 'grep -n line src/grepped.py')"
expect 'a read from a pipe is silent' '^$' "$(bash_event 'git show HEAD:src/other.py | sed -n 1,5p')"
expect 'a directory is silent' '^$' "$(bash_event 'cat src')"
expect 'an unexpanded variable is silent' '^$' "$(bash_event 'cat "$UNSET_SHELL_READS_DIR/src/other.py"')"
expect 'output mentioning cat is silent' '^$' "$(bash_event 'echo pets' main '' 'the cat sat; sed and head')"

if ((failures > 0)); then
  exit 1
fi

printf 'shell-reads tests passed\n'
