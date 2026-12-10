#!/usr/bin/env bash
# shellcheck disable=SC2016 # commands under test hold literal shell expansions
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-keep-cwd-test.XXXXXX")"
readonly temporary_root
real_root="$(cd -- "$temporary_root" && pwd -P)"
readonly real_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/keep-cwd.sh"
readonly safe_remove="$repository_root/resources/payload/.agents/skills/use-worktrees/scripts/safe-remove.sh"
readonly project="$real_root/project"
readonly worktree="$project/.worktrees/feature"
export XDG_STATE_HOME="$temporary_root/state"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com

: >"$GIT_CONFIG_GLOBAL"
git init -q -b main "$project"
git -C "$project" commit -q --allow-empty -m start
git -C "$project" worktree add -q -b feature "$worktree"
mkdir -p "$worktree/src/deep" "$real_root/elsewhere"
ln -s "$project" "$real_root/link"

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
  local command="$1" cwd="${2:-$worktree}"

  jq -nc --arg cwd "$cwd" --arg command "$command" \
    '{session_id: "test", cwd: $cwd, hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $command}}' \
    | sh "$hook"
}

expect 'removing the worktree the session is in is denied' \
  "\"deny\".*$worktree.*cd" "$(check "git worktree remove $worktree")"
expect 'removing it after cd in the same command is denied' '"deny"' "$(check "cd $project && git worktree remove .worktrees/feature")"
expect 'removing it with git -C is denied' '"deny"' "$(check "git -C $project worktree remove --force .worktrees/feature")"
expect 'removing it from a subdirectory is denied' '"deny"' "$(check "git -C $project worktree remove .worktrees/feature" "$worktree/src/deep")"
expect 'repeated git -C options resolve in turn' '"deny"' "$(check "git -C $project -C . worktree remove .worktrees/feature" "$worktree/src/deep")"
expect 'removing it through a symlink is denied' '"deny"' "$(check "git worktree remove $real_root/link/.worktrees/feature")"
expect 'removing it through the unresolved temporary path is denied' '"deny"' "$(check "rm -rf $temporary_root/project/.worktrees/feature")"
expect 'removing it from the session cwd given unresolved is denied' '"deny"' "$(check "rm -rf $worktree" "$temporary_root/project/.worktrees/feature")"
expect 'removing a parent with rm -rf is denied' '"deny"' "$(check "rm -rf $project")"
expect 'removing it with rm -fr is denied' '"deny"' "$(check "rm -fr ../feature")"
expect 'removing it with rm -R is denied' '"deny"' "$(check "rm -R -f $worktree")"
expect 'a quoted > before it is an operand, not a redirect' '"deny"' "$(check "rm -rf build '>' $worktree")"
expect 'a Codex event is checked' '"deny"' "$(jq -nc --arg cwd "$worktree" --arg command "git worktree remove $worktree" '{session_id: "codex-session", cwd: $cwd, tool_input: {command: $command}}' | sh "$hook" codex)"
expect 'removing it with rm --recursive is denied' '"deny"' "$(check "rm --recursive --force $worktree/")"
expect 'removing it with safe-remove is denied' '"deny"' "$(check "bash $safe_remove $worktree")"

expect 'removing the worktree from the main checkout is allowed' '^$' "$(check 'git worktree remove .worktrees/feature' "$project")"
expect 'removing a directory inside the session cwd is allowed' '^$' "$(check 'rm -rf src/deep')"
expect 'removing files without -r is allowed' '^$' "$(check "rm -f $worktree/notes.txt")"
expect 'removing another directory is allowed' '^$' "$(check "rm -rf $real_root/elsewhere")"
expect 'removing the symlink itself is allowed' '^$' "$(check "rm -f $real_root/link" "$project")"
expect 'an unexpanded variable is allowed' '^$' "$(check 'rm -rf "$UNSET_KEEP_CWD_DIR"')"
expect 'a quoted mention is allowed' '^$' "$(check "echo 'rm -rf $worktree'")"
expect 'listing worktrees is allowed' '^$' "$(check 'git worktree list')"

if ((failures > 0)); then
  exit 1
fi

printf 'keep-cwd tests passed\n'
