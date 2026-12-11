#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-watch-pr-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/watch-pr.sh"
readonly remote="$temporary_root/remote.git"
readonly project="$temporary_root/project"
readonly other="$temporary_root/other"
readonly stub_bin="$temporary_root/stub-bin"
readonly bare_bin="$temporary_root/bare-bin"
readonly gh_calls="$temporary_root/gh-calls"
export GH_STUB_OPEN="$temporary_root/open-branches"
export GH_STUB_MODE=normal
export GH_STUB_CALLS="$gh_calls"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export XDG_STATE_HOME="$temporary_root/state"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com

mkdir -p "$stub_bin" "$bare_bin"
: >"$GIT_CONFIG_GLOBAL"
: >"$gh_calls"
printf 'feature\nhead-push\nhttps://example.com/pull/8\n8\n' >"$GH_STUB_OPEN"

cat >"$stub_bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

printf '%s\n' "$*" >>"$GH_STUB_CALLS"

case "$GH_STUB_MODE" in
  unauthenticated) printf 'To get started with the CLI, please run: auth login\n' >&2; exit 4 ;;
  slow) sleep 10 ;;
esac

if [[ "$1 $2 ${4:-}" == "pr view --json" && "${5:-}" == assignees* ]]; then
  state=OPEN
  [[ "$3" != https://example.com/pull/9 ]] || state=MERGED
  printf '{"state":"%s","assignees":[%s]}\n' "$state" "${GH_STUB_ASSIGNEES:-}"
  exit 0
fi

if [[ "$1 $2" == "pr edit" ]]; then
  [[ "$GH_STUB_MODE" != edit-fails ]] || { printf 'GraphQL: Could not resolve to a User\n' >&2; exit 1; }
  printf '%s\n' "$3"
  exit 0
fi

if [[ "$1 $2" == "pr view" && ( "$3" == 9 || "$3" == 10 ) ]]; then
  state=MERGED
  [[ "$3" != 10 ]] || state=CLOSED
  printf '{"state":"%s","url":"https://example.com/pull/%s"}\n' "$state" "$3"
  exit 0
fi

if [[ "$1 $2 ${4:-} ${5:-}" == "pr view --repo owner/other" && "$3" == 12 ]]; then
  printf '{"state":"OPEN","url":"https://example.com/other/pull/12"}\n'
  exit 0
fi

if [[ "$1 $2" == "pr view" ]] && grep -Fxq "$3" "$GH_STUB_OPEN"; then
  printf '{"state":"OPEN","url":"https://example.com/pull/%s"}\n' "${GH_STUB_NUMBER:-7}"
  exit 0
fi

printf 'no pull requests found for branch "%s"\n' "$3" >&2
exit 1
EOF
chmod +x "$stub_bin/gh"

for tool in git python3 cat dirname sh; do
  ln -s "$(command -v "$tool")" "$bare_bin/$tool"
done

git init -q --bare -b main "$remote"
git init -q -b main "$project"
git -C "$project" commit -q --allow-empty -m start
git -C "$project" remote add origin "$remote"
git -C "$project" push -q -u origin main
git clone -q "$remote" "$other"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

run() {
  local command="$1" cwd="${2:-$project}" executed="${3:-$1}" session="${WATCH_SESSION:-$RANDOM$RANDOM}" output

  output="$(cd "$cwd" && bash -c "$executed" 2>&1 || true)"
  jq -nc --arg session "$session" --arg cwd "$cwd" --arg command "$command" --arg output "$output" \
    '{session_id: $session, cwd: $cwd, hook_event_name: "PostToolUse", tool_name: "Bash", tool_input: {command: $command}, tool_response: {stdout: $output, stderr: "", interrupted: false}}' \
    | PATH="$stub_bin:$PATH" sh "$hook"
}

commit() {
  git -C "$project" commit -q --allow-empty -m "$1"
}

git -C "$project" switch -q -c feature
commit 'feature work'
expect 'a push to a branch with an open pull request adds context' \
  '"hookEventName": "PostToolUse".*"additionalContext".*https://example.com/pull/7.*watch-pr' "$(run 'git push -u origin feature')"

commit 'more work'
expect 'a later push with no arguments adds context' 'watch-pr' "$(run 'git push')"

commit 'quiet work'
expect 'a push after cd adds context' 'watch-pr' "$(run "cd $project && git push 2>&1 | tail -n 1" "$temporary_root")"

commit 'elsewhere work'
expect 'a push with -C adds context' 'watch-pr' "$(run "git -C $project push" "$temporary_root")"
commit 'more elsewhere work'
expect 'repeated git -C options resolve in turn' 'watch-pr' "$(run "git -C $project -C . push" "$temporary_root")"

commit 'wrapped work'
expect 'a push under timeout adds context' 'watch-pr' "$(run 'timeout 60 git push')"

commit 'shell work'
expect 'a push inside bash -c adds context' 'watch-pr' "$(run "bash -c 'git push'")"

commit 'env work'
expect 'a push under env -C adds context' 'watch-pr' "$(run "env -C $project git push" "$temporary_root")"

git -C "$project" switch -q -c lonely
commit 'lonely work'
expect 'a push to a branch without a pull request is silent' '^$' "$(run 'git push -u origin lonely')"

git -C "$project" switch -q feature
git -C "$other" fetch -q origin feature
git -C "$other" switch -q feature
git -C "$other" commit -q --allow-empty -m 'someone else'
git -C "$other" push -q origin feature
commit 'diverged work'
: >"$gh_calls"
expect 'a rejected push piped through tail is silent' '^$' "$(run 'git push 2>&1 | tail -n 1')"
expect 'a rejected push never asks about the pull request' '^$' "$(cat "$gh_calls")"
git -C "$project" pull -q --rebase origin feature

git -C "$project" tag v1
expect 'a tag push is silent' '^$' "$(run 'git push origin v1')"
expect 'a push of all tags is silent' '^$' "$(run 'git push --tags')"
expect 'a dry run is silent' '^$' "$(run 'git push --dry-run origin feature')"

git -C "$project" switch -q -c head-push
commit 'head work'
expect 'a push of HEAD adds context' 'watch-pr' "$(run 'git push -u origin HEAD')"
expect 'a branch deletion is silent' '^$' "$(run 'git push origin --delete lonely')"

commit 'unauthenticated work'
expect 'an unauthenticated gh is silent' '^$' "$(GH_STUB_MODE=unauthenticated run 'git push')"

commit 'slow work'
started_at="$SECONDS"
expect 'a slow gh is silent' '^$' "$(GH_STUB_MODE=slow run 'git push')"
expect 'a slow gh is cut short' '^[0-5]$' "$((SECONDS - started_at))"

commit 'no gh work'
expect 'a missing gh is silent' '^$' "$(
  output="$(cd "$project" && git push 2>&1)"
  jq -nc --arg s "${WATCH_SESSION:-$RANDOM$RANDOM}" --arg cwd "$project" --arg output "$output" \
    '{session_id: $s, cwd: $cwd, tool_name: "Bash", tool_input: {command: "git push"}, tool_response: {stdout: $output, stderr: ""}}' \
    | PATH="$bare_bin:/usr/bin:/bin" "$bare_bin/sh" "$hook"
)"

open_pull_request() {
  jq -nc --arg s "${WATCH_SESSION:-$RANDOM$RANDOM}" --arg cwd "$project" \
    '{session_id: $s, cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr create --draft --fill"}, tool_response: {stdout: "Creating draft pull request\nhttps://example.com/pull/8\n", stderr: ""}}' \
    | PATH="$stub_bin:$PATH" sh "$hook"
}

: >"$gh_calls"
expect 'opening an unassigned pull request assigns you' 'assigned you.*watch-pr' "$(open_pull_request)"
expect 'opening an unassigned pull request runs the assignment' 'pr edit https://example.com/pull/8 --add-assignee @me' "$(cat "$gh_calls")"

: >"$gh_calls"
expect 'opening an assigned pull request only adds watch context' '^[^@]*watch-pr[^@]*$' "$(GH_STUB_ASSIGNEES='{"login":"someone"}' open_pull_request)"
expect 'opening an assigned pull request leaves its assignees alone' '^0$' "$(grep -c 'pr edit' "$gh_calls" || true)"

expect 'a failed assignment asks you to assign the author' 'Assign the author.*--add-assignee @me.*watch-pr' "$(GH_STUB_MODE=edit-fails open_pull_request)"
expect 'an unauthenticated gh asks you to assign the author' 'Assign the author' "$(GH_STUB_MODE=unauthenticated open_pull_request)"
expect 'a failed pull request creation is silent' '^$' "$(
  jq -nc --arg s "${WATCH_SESSION:-$RANDOM$RANDOM}" --arg cwd "$project" \
    '{session_id: $s, cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr create --fill"}, tool_response: {stdout: "", stderr: "a pull request already exists"}}' \
    | PATH="$stub_bin:$PATH" sh "$hook"
)"
: >"$gh_calls"
expect 'an existing pull request named by a failed creation is not assigned' '^$' "$(
  jq -nc --arg s "${WATCH_SESSION:-$RANDOM$RANDOM}" --arg cwd "$project" \
    '{session_id: $s, cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr create --fill 2>&1 | tail -n 3"}, tool_response: {stdout: "a pull request for branch \"feature\" into branch \"main\" already exists:\nhttps://example.com/pull/5\n", stderr: ""}}' \
    | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'an existing pull request is never edited' '^0$' "$(grep -c 'pr edit' "$gh_calls" || true)"
: >"$gh_calls"
expect 'a push chained with opening a pull request assigns you' 'opened a pull request.*assigned you' "$(
  jq -nc --arg s "${WATCH_SESSION:-$RANDOM$RANDOM}" --arg cwd "$project" \
    '{session_id: $s, cwd: $cwd, tool_name: "Bash", tool_input: {command: "git push -u origin head-push && gh pr create --draft --fill"}, tool_response: {stdout: "Creating draft pull request\nhttps://example.com/pull/8\n", stderr: ""}}' \
    | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'marking a pull request ready adds context' 'watch-pr' "$(
  jq -nc --arg s "${WATCH_SESSION:-$RANDOM$RANDOM}" --arg cwd "$project" '{session_id: $s, cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr ready 8"}, tool_response: {stdout: "", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'other commands are silent' '^$' "$(
  jq -nc --arg s "${WATCH_SESSION:-$RANDOM$RANDOM}" --arg cwd "$project" '{session_id: $s, cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr view 8 && git status"}, tool_response: {stdout: "", stderr: ""}}' | sh "$hook"
)"

commit 'once work'
expect 'the first push to a pull request in a session reminds' 'watch-pr' "$(WATCH_SESSION=once run 'git push')"
commit 'twice work'
expect 'a second push to the same pull request in one session is silent' '^$' "$(WATCH_SESSION=once run 'git push')"
expect 'marking that pull request ready in the same session is silent' '^$' "$(
  jq -nc --arg cwd "$project" '{session_id: "once", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr ready"}, tool_response: {stdout: "", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'a pull request merged in the command that opened it is silent' '^$' "$(
  jq -nc --arg cwd "$project" '{session_id: "merged", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr create --fill && gh pr merge --squash"}, tool_response: {stdout: "https://example.com/pull/9\n", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'marking a closed pull request ready is silent' '^$' "$(
  jq -nc --arg cwd "$project" '{session_id: "closed", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr ready 10"}, tool_response: {stdout: "", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'marking a pull request in another repository ready looks it up there' 'watch-pr' "$(
  jq -nc --arg cwd "$project" '{session_id: "other-repo", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr ready 12 -R owner/other"}, tool_response: {stdout: "", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'the repository option before the number is read as the repository' 'watch-pr' "$(
  jq -nc --arg cwd "$project" '{session_id: "other-repo-first", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr ready --repo owner/other 12"}, tool_response: {stdout: "", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'opening a pull request reminds once for that session' 'opened a pull request' "$(
  jq -nc --arg cwd "$project" '{session_id: "flow", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr create --fill"}, tool_response: {stdout: "https://example.com/pull/8\n", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
commit 'flow work'
expect 'a later push to the pull request it opened is silent' '^$' "$(GH_STUB_NUMBER=8 WATCH_SESSION=flow run 'git push')"
expect 'a subagent of that session is still reminded' 'watch-pr' "$(
  jq -nc --arg cwd "$project" '{session_id: "flow", agent_id: "helper", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr ready 8"}, tool_response: {stdout: "", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"
expect 'marking a merged pull request ready is silent' '^$' "$(
  jq -nc --arg cwd "$project" '{session_id: "merged", cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr ready 9 && gh pr merge 9"}, tool_response: {stdout: "", stderr: ""}}' | PATH="$stub_bin:$PATH" sh "$hook"
)"

commit 'xargs work'
expect 'a push through xargs -I adds context' 'watch-pr' "$(run 'echo once | xargs -I {} git push')"
commit 'sudo work'
expect 'a push through sudo -u adds context' 'watch-pr' "$(run 'sudo -u builder git push' "$project" 'git push')"
commit 'env work'
expect 'a push through env -u adds context' 'watch-pr' "$(run 'env -u LANG git push')"
commit 'command work'
expect 'a push through command adds context' 'watch-pr' "$(run 'command git push')"

if ((failures > 0)); then
  exit 1
fi

printf 'watch-pr tests passed\n'
