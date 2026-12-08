#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-public-repo-guard-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/public-repo-guard.sh"
readonly project="$temporary_root/project"
readonly stub_bin="$temporary_root/stub-bin"
readonly bare_bin="$temporary_root/bare-bin"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_CACHE_HOME="$temporary_root/cache"
export XDG_STATE_HOME="$temporary_root/state"
export GH_STUB_CALLS="$temporary_root/gh-calls"
export GH_STUB_MODE=online
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com
unset GH_REPO
readonly denylist="$XDG_CONFIG_HOME/agents/public-denylist"

mkdir -p "$stub_bin" "$bare_bin" "$XDG_CONFIG_HOME/agents"
: >"$GIT_CONFIG_GLOBAL"
: >"$GH_STUB_CALLS"

cat >"$denylist" <<'EOF'
# synthetic terms
acme
\bACME-[0-9]+\b

wile\s+coyote
EOF

cat >"$stub_bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

printf '%s\n' "$*" >>"$GH_STUB_CALLS"

if [[ "$GH_STUB_MODE" == offline ]]; then
  printf 'error connecting to api.github.com\n' >&2
  exit 1
fi

case "$1 $2 $3" in
  'repo view example/open-tool') printf 'PUBLIC\n' ;;
  'repo view example/closed-tool') printf 'PRIVATE\n' ;;
  'repo view example/company-tool') printf 'INTERNAL\n' ;;
  *) printf 'Could not resolve to a Repository\n' >&2; exit 1 ;;
esac
EOF
chmod +x "$stub_bin/gh"

for tool in git python3 cat dirname sh tr; do
  ln -s "$(command -v "$tool")" "$bare_bin/$tool"
done

git init -q -b main "$project"
printf 'hello\nacme legacy line\n' >"$project/README.md"
git -C "$project" add README.md
git -C "$project" commit -q -m start
git -C "$project" remote add origin https://github.com/example/open-tool.git
git -C "$project" update-ref refs/remotes/origin/main main
git -C "$project" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main
git -C "$project" switch -q -c feature

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

refute() {
  local label="$1" pattern="$2" output="$3"

  if [[ ! "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

run() {
  local command="$1" cwd="${2:-$project}" session="${3:-test}"

  jq -nc --arg cwd "$cwd" --arg command "$command" --arg session "$session" \
    '{session_id: $session, cwd: $cwd, hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $command}}' \
    | PATH="$stub_bin:$PATH" sh "$hook"
}

commit_file() {
  local path="$1" content="$2" message="$3"

  printf '%b' "$content" >"$project/$path"
  git -C "$project" add -- "$path"
  git -C "$project" commit -q -m "$message"
}

reset_feature() {
  git -C "$project" switch -q main
  git -C "$project" branch -q -D feature
  git -C "$project" switch -q -c feature
}

use_remote() {
  git -C "$project" remote set-url origin "https://github.com/example/$1.git"
}

commit_file clean.txt 'nothing to see\n' 'Add a clean file'
expect 'other commands are allowed' '^$' "$(run 'git status && ls')"
expect 'a clean push to a public repository is allowed' '^$' "$(run 'git push -u origin feature')"
expect 'a line already on the remote is not flagged' '^$' "$(run 'git push')"

commit_file notes.txt 'first\ncall about ACME-123 today\n' 'Add notes'
output="$(run 'git push -u origin feature')"
expect 'an added line is denied' '"permissionDecision": "deny"' "$output"
expect 'an added line is listed with its location and match' 'notes\.txt:2.*ACME-123' "$output"
expect 'the denial says to remove the match and retry' 'Remove.*retry' "$output"
refute 'a match does not print other list entries' 'coyote|\[0-9\]|synthetic|wile' "$output"
refute 'a match does not print the existing remote line' 'README' "$output"

use_remote closed-tool
expect 'a private repository is not scanned' '^$' "$(run 'git push -u origin feature')"
use_remote company-tool
expect 'an internal repository is not scanned' '^$' "$(run 'git push -u origin feature')"
use_remote open-tool

: >"$GH_STUB_CALLS"
run 'git push -u origin feature' >/dev/null || true
expect 'the visibility is cached per repository' '^$' "$(cat "$GH_STUB_CALLS")"

reset_feature
git -C "$project" commit -q --allow-empty -m 'Fix the acme importer'
output="$(run 'git push origin feature')"
expect 'a commit message is denied' 'commit [0-9a-f]{7,} message.*acme' "$output"

reset_feature
commit_file Acme-plan.txt 'plain\n' 'Add a plan'
expect 'an added file name is denied' 'Acme-plan\.txt.*file name.*Acme' "$(run 'git push origin feature')"

reset_feature
commit_file moved.txt 'plain\n' 'Add a file'
git -C "$project" update-ref refs/remotes/origin/feature feature
git -C "$project" mv moved.txt acme-moved.txt
git -C "$project" commit -q -m 'Rename a file'
expect 'a renamed file name is denied' 'acme-moved\.txt.*file name' "$(run 'git push origin feature')"
git -C "$project" update-ref -d refs/remotes/origin/feature

reset_feature
commit_file later.txt 'wile  coyote\n' 'Add a line'
commit_file later.txt 'gone\n' 'Remove the line'
expect 'a line added then removed before the push is denied' 'later\.txt:1.*wile  coyote' "$(run 'git push origin feature')"

reset_feature
commit_file clean.txt 'nothing\n' 'Add a clean file'
expect 'a branch name is denied' 'ACME-7-fix \(ref name\)' "$(run 'git push -u origin HEAD:ACME-7-fix')"
expect 'a commit before a push in one command is denied' 'own command' "$(run 'git commit -qm change && git push')"

expect 'a pull request title is denied' 'PR title.*acme' "$(run "gh pr create --title 'acme fix' --body 'plain'")"
expect 'a pull request body is denied' 'PR body.*ACME-42' "$(run "gh pr create -t 'Fix' -b 'Fixes ACME-42'")"
printf 'Summary\n\nTouches the acme flow\n' >"$temporary_root/body.md"
expect 'a pull request body file is denied' 'body\.md:3.*acme' "$(run "gh pr create -t Fix --body-file $temporary_root/body.md")"
heredoc_command="$(
  cat <<'EOF'
gh pr create -t Fix -F - <<'BODY'
Touches acme
BODY
EOF
)"
substituted_command="$(
  cat <<'EOF'
gh pr create -t Fix --body "$(cat <<'BODY'
Touches acme
BODY
)"
EOF
)"
expect 'a heredoc body is denied' 'PR body.*acme' "$(run "$heredoc_command")"
expect 'a heredoc in a substitution is denied' 'PR body.*acme' "$(run "$substituted_command")"
expect 'a clean pull request is allowed' '^$' "$(run "gh pr create -t 'Fix the importer' -b 'Plain words with \`code\`'")"
expect 'a pull request comment is denied' 'PR comment body.*acme' "$(run "gh pr comment 5 --body 'see acme'")"
expect 'a release note is denied' 'release notes.*acme' "$(run "gh release create v1 --notes 'acme support'")"
expect 'an issue in a private repository is allowed' '^$' "$(run "gh issue create -R example/closed-tool -t 'acme bug'")"
expect 'an issue in a public repository is denied' 'issue title.*acme' "$(run "gh issue create --repo example/open-tool -t 'acme bug'")"
expect 'a pull request named by URL uses its repository' '^$' \
  "$(run "gh pr edit https://github.com/example/closed-tool/pull/3 --body 'acme'")"
printf 'line\nacme\n' >"$temporary_root/snippet.txt"
expect 'a gist file is denied' 'snippet\.txt:2.*acme' "$(run "gh gist create -d Snippet $temporary_root/snippet.txt")"

output="$(run "git status; echo ok | cat && gh pr comment 5 -b 'ACME-9 done'" "$temporary_root")"
expect 'a command after others is denied' 'ACME-9' "$output"
refute 'the other commands are not mistaken for targets' 'README' "$output"

commit_file second.txt 'ACME-77\n' 'Add another file'
output="$(run "git -C $project push origin feature" "$temporary_root")"
expect 'a push with -C from elsewhere is denied' 'second\.txt:1' "$output"
refute 'a match inside a longer match on the same line is not repeated' 'matches \\"ACME\\"' "$output"
expect 'a push after cd is denied' 'second\.txt:1' "$(run "cd $project && git push origin feature | tail -n 1" "$temporary_root")"
expect 'a push with redirected output is denied' 'second\.txt:1' "$(run 'git push origin feature 2>&1 | tail -n 1')"
git -C "$project" config branch.feature.remote origin
expect 'a bare push with redirected output is denied' 'second\.txt:1' "$(run 'git push 2>&1')"
expect 'a push whose commits cannot be read is denied' 'deny.*could not read' "$(run 'git push origin missing-branch')"
expect 'a body file that does not exist yet is denied' 'deny.*does not exist' "$(run "gh pr create -t Fix -F $temporary_root/later.md")"
expect 'a body built by a command is denied' 'deny.*built by a command' "$(run "gh pr create -t Fix --body \"\$(cat $temporary_root/body.md)\"")"
expect 'a gh command with redirected output is checked' 'PR body.*acme' "$(run "gh pr create -t Fix -b acme >/dev/null 2>&1")"

use_remote unseen-tool
expect 'an unknown repository is scanned' 'second\.txt:1' "$(run 'git push origin feature')"
GH_STUB_MODE=offline
expect 'an offline check is scanned' 'second\.txt:1' "$(run 'git push origin feature')"
GH_STUB_MODE=online
expect 'a missing gh is scanned' 'second\.txt:1' "$(
  jq -nc --arg cwd "$project" '{session_id: "test", cwd: $cwd, tool_name: "Bash", tool_input: {command: "git push origin feature"}}' \
    | PATH="$bare_bin" "$bare_bin/sh" "$hook"
)"
use_remote open-tool

mv "$denylist" "$denylist.off"
output="$(run 'git push origin feature' "$project" quiet-session)"
expect 'no list allows the push' '^$|"systemMessage"' "$output"
refute 'no list never denies' 'permissionDecision' "$output"
expect 'no list is mentioned once' 'public-denylist' "$output"
expect 'no list is mentioned only once per session' '^$' "$(run 'git push origin feature' "$project" quiet-session)"

printf 'acme\n(unclosed\n' >"$denylist"
output="$(run 'git push origin feature')"
expect 'an invalid pattern denies with its line number' 'deny.*line 2' "$output"
refute 'an invalid pattern is not printed' 'unclosed' "$output"
mv "$denylist.off" "$denylist"

if ((failures > 0)); then
  exit 1
fi

printf 'public-repo-guard tests passed\n'
