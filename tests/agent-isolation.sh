#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-agent-isolation-test.XXXXXX")"
temporary_root="$(cd -- "$temporary_root" && pwd -P)"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/agent-isolation.sh"
readonly project="$temporary_root/project"
readonly worktree="$project/.worktrees/feature"
readonly other="$temporary_root/other"
export XDG_STATE_HOME="$temporary_root/state"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com

: >"$GIT_CONFIG_GLOBAL"
git init -q -b main "$project"
git -C "$project" commit -q --allow-empty -m start
git -C "$project" worktree add -q -b feature "$worktree"
git init -q -b main "$other"
printf 'notes\n' >"$other/README.md"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

check() {
  local prompt="$1" isolation="${2-worktree}" tool="${3:-Agent}"

  jq -nc --arg cwd "$project" --arg prompt "$prompt" --arg isolation "$isolation" --arg tool "$tool" \
    '{session_id: "test", cwd: $cwd, hook_event_name: "PreToolUse", tool_name: $tool,
      tool_input: ({description: "Fix it", prompt: $prompt} + (if $isolation == "" then {} else {isolation: $isolation} end))}' \
    | sh "$hook"
}

expect 'an isolated agent sent to an existing worktree is denied' \
  "\"deny\".*$worktree.*without isolation" "$(check "Work only in $worktree. Run the tests.")"
expect 'a worktree path in backticks is denied' '"deny"' "$(check "Your folder is \`$worktree\`, start there.")"
expect 'a path inside the worktree is denied' '"deny"' "$(check "Edit $worktree/src/app.py and commit.")"
expect 'an isolated agent sent to another checkout is denied' '"deny"' "$(check "Work in $other, then report.")"
expect 'the Task tool name is checked too' '"deny"' "$(check "Work only in $worktree." worktree Task)"

expect 'a file read from another checkout is allowed' '^$' "$(check "Read $other/README.md for context, then fix the bug here.")"
expect 'the session checkout itself is allowed' '^$' "$(check "The repository is $project.")"
expect 'an agent without isolation is allowed' '^$' "$(check "Work only in $worktree." '')"
expect 'an isolated agent without paths is allowed' '^$' "$(check 'Add a test for the parser.')"
expect 'a path that does not exist is allowed' '^$' "$(check "Create $temporary_root/new-folder for the output.")"

if ((failures > 0)); then
  exit 1
fi

printf 'agent-isolation tests passed\n'
