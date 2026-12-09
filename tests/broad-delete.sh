#!/usr/bin/env bash
# shellcheck disable=SC2016 # commands under test hold literal shell expansions
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-broad-delete-test.XXXXXX")"
temporary_root="$(cd -- "$temporary_root" && pwd -P)"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/broad-delete.sh"
readonly project="$temporary_root/project"
readonly scratch="$temporary_root/test-session/scratchpad"
readonly clone="$temporary_root/clone"
export XDG_STATE_HOME="$temporary_root/state"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com

: >"$GIT_CONFIG_GLOBAL"
mkdir -p "$project/build/output" "$scratch/run"
git init -q -b main "$project"
git -C "$project" commit -q --allow-empty -m start
git -C "$project" worktree add -q -b feature "$project/.claude/worktrees/feature"
git clone -q "$project" "$clone"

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
  jq -nc --arg cwd "$project" --arg command "$1" \
    '{session_id: "test-session", cwd: $cwd, hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $command}}' \
    | sh "$hook"
}

readonly denied='"deny".*List the exact paths you created and delete those; a recursive delete with a glob or variable can remove other sessions.* files'

expect 'a glob after a quoted variable is denied' "$denied" "$(check 'rm -rf "$dir"/*')"
expect 'a glob in a scratch folder is denied' "$denied" "$(check 'rm -rf scratchpad/*')"
expect 'an unquoted variable is denied' "$denied" "$(check 'rm -rf $TMPDIR/build')"
expect 'a known variable is still denied' "$denied" "$(check 'rm -rf "$HOME/build"')"
expect 'a quoted command substitution is denied' "$denied" "$(check 'rm -rf "$(cat paths.txt)"')"
expect 'an unquoted command substitution is denied' "$denied" "$(check 'rm -rf $(cat paths.txt)')"
expect 'a backtick substitution is denied' "$denied" "$(check 'rm -rf `cat paths.txt`')"
expect 'rm fed by xargs is denied' "$denied" "$(check 'cat paths.txt | xargs rm -rf')"
expect 'rm -fr with a glob is denied' "$denied" "$(check 'rm -fr build/*')"
expect 'rm --recursive with a glob is denied' "$denied" "$(check 'rm --recursive build/?')"
expect 'find -delete with a name pattern is denied' "$denied" "$(check "find . -name '*.pyc' -delete")"
expect 'find -delete from a variable is denied' "$denied" "$(check 'find "$dir" -type f -delete')"
expect 'find -exec rm -r is denied' "$denied" "$(check "find build -name 'cache*' -exec rm -rf {} +")"
expect 'the repository root is denied' "$denied" "$(check "rm -rf $project")"
expect 'the current directory at the repository root is denied' "$denied" "$(check 'rm -rf .')"
expect 'find -delete from the repository root is denied' "$denied" "$(check 'find -type f -delete')"
expect 'a worktrees folder is denied' "$denied" "$(check 'rm -rf .claude/worktrees')"
expect 'the session scratch root is denied' "$denied" "$(check "rm -rf $scratch")"
expect 'the home directory is denied' "$denied" "$(check 'rm -rf ~')"
expect 'the temporary root is denied' "$denied" "$(check 'rm -rf /tmp')"
expect 'a guarded variable with a glob is denied' "$denied" "$(check 'rm -rf "${dir:?}"/*')"
expect 'a braced variable without a guard is denied' "$denied" "$(check 'rm -rf "${dir}"')"
expect 'a guarded variable naming home is denied' "$denied" "$(check 'rm -rf "${HOME:?}"')"
expect 'rm inside sh -c is checked' "$denied" "$(check "sh -c 'rm -rf build/*'")"
expect 'a Codex event is checked' "$denied" "$(jq -nc --arg cwd "$project" '{session_id: "codex-session", cwd: $cwd, tool_input: {command: "rm -rf build/*"}}' | sh "$hook" codex)"
expect 'the parent of a guarded variable is denied' "$denied" "$(check 'rm -rf "${dir:?}/.."')"
expect 'a mktemp variable without a guard is denied' "$denied" "$(check 'tmp=$(mktemp -d); rm -rf "$tmp"')"
expect 'the denial names the guarded form' 'write it as \\"\$\{name:\?\}\\"' "$(check 'rm -rf "$tmp"')"
expect 'a quoted mktemp path leaves later commands checked' "$denied" "$(check 'd="$(mktemp -d)/x"; find . -type f -delete')"
expect 'a loop variable inside bash -c is denied' "$denied" "$(check "tmp=\$(mktemp -d); bash -c 'for tmp in ~/*; do rm -rf \"\$tmp\"; done'")"
expect 'an alternate-value expansion is denied' "$denied" "$(check 'rm -rf "${tmp:+~}"')"
expect 'a quoted > is an operand, not a redirect' "$denied" "$(check "rm -rf build '>' ~/*")"

expect 'an explicit temporary path is allowed' '^$' "$(check 'rm -rf /tmp/x/build')"
expect 'an explicit project path is allowed' '^$' "$(check 'rm -rf build/output')"
expect 'an explicit scratch path is allowed' '^$' "$(check "rm -rf $scratch/run")"
expect 'an explicit worktree inside the worktrees folder is allowed' '^$' "$(check 'rm -rf .claude/worktrees/feature')"
expect 'an explicit throwaway clone is allowed' '^$' "$(check "rm -rf $clone")"
expect 'a non-recursive glob is allowed' '^$' "$(check 'rm -f *.log')"
expect 'find -delete on an explicit path is allowed' '^$' "$(check 'find /tmp/x/build -type f -delete')"
expect 'find without -delete is allowed' '^$' "$(check "find . -name '*.pyc'")"
expect 'a quoted mention is allowed' '^$' "$(check "echo 'rm -rf *'")"
expect 'a quoted guarded variable is allowed' '^$' "$(check 'rm -rf "${dir:?}"')"
expect 'a guarded variable with a path is allowed' '^$' "$(check 'rm -rf "${dir:?set dir first}"/build')"
expect 'a guarded mktemp variable is allowed' '^$' "$(check 'tmp=$(mktemp -d); rm -rf "${tmp:?}"')"
expect 'an unquoted guarded variable is allowed' '^$' "$(check 'rm -rf ${tmp:?}')"
expect 'a redirect target is not a delete operand' '^$' "$(check 'rm -rf build/output >"$log" 2>&1')"

if ((failures > 0)); then
  exit 1
fi

printf 'broad-delete tests passed\n'
