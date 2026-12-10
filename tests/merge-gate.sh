#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-merge-gate-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/merge-gate.sh"
readonly shop="$temporary_root/shop"
readonly other="$temporary_root/other"
readonly bare="$temporary_root/bare"
readonly python_stub="$temporary_root/python-stub"
readonly gh_stub="$temporary_root/gh-stub"
readonly allowed="$temporary_root/config/agents/merge-allowed"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export CLAUDE_CODE_ENTRYPOINT=sdk-cli
unset GH_REPO

mkdir -p "$XDG_CONFIG_HOME/agents" "$python_stub" "$gh_stub"
printf '#!/bin/sh\necho python-started\n' >"$python_stub/python3"
printf '#!/bin/sh\nexit 1\n' >"$gh_stub/gh"
chmod +x "$python_stub/python3" "$gh_stub/gh"

repository() {
  local path="$1" url="$2" default_branch="$3"
  git init -q -b "$default_branch" "$path"
  git -C "$path" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false commit -q --allow-empty -m base
  git -C "$path" remote add origin "$url"
  git -C "$path" update-ref "refs/remotes/origin/$default_branch" HEAD
  git -C "$path" symbolic-ref "refs/remotes/origin/HEAD" "refs/remotes/origin/$default_branch"
  git -C "$path" branch -q -u "origin/$default_branch"
}

repository "$shop" git@github.com:acme/shop.git trunk
repository "$other" https://github.com/acme/other.git develop
git init -q -b work "$bare"
git -C "$bare" remote add origin git@github.com:acme/bare.git

failures=0

expect() {
  local label="$1" expected="$2" actual="$3"

  if [[ "$actual" == "$expected" ]]; then
    return
  fi

  printf 'FAIL %s:\n  expected %s\n  got      %s\n' "$label" "$expected" "$actual" >&2
  failures=$((failures + 1))
}

run() {
  local command="$1" cwd="${2:-$shop}"
  jq -nc --arg command "$command" --arg cwd "$cwd" \
    '{session_id: "session", transcript_path: "/tmp/merge/session.jsonl", cwd: $cwd, tool_name: "Bash", tool_input: {command: $command}}' \
    | sh "$hook"
}

decision() {
  run "$@" | jq -rs '.[0].hookSpecificOutput.permissionDecision // "none"'
}

expect 'a headless merge is denied' deny "$(decision 'gh pr merge 12 --squash')"
expect 'the denial says why' "Merging is the user's call. Ask them first." "$(run 'gh pr merge 12' | jq -r '.hookSpecificOutput.permissionDecisionReason')"
expect 'an mcp run is headless' deny "$(CLAUDE_CODE_ENTRYPOINT=mcp decision 'gh pr merge 12')"
expect 'an interactive merge is left to the permission flow' none "$(CLAUDE_CODE_ENTRYPOINT=cli decision 'gh pr merge 12')"
expect 'an unset entrypoint is left to the permission flow' none "$(CLAUDE_CODE_ENTRYPOINT='' decision 'gh pr merge 12')"
expect 'other gh commands are left alone' none "$(decision 'gh pr view 12')"
expect 'a merge behind env is denied' deny "$(decision 'env GH_TOKEN=x gh pr merge 12')"
expect 'a merge behind timeout is denied' deny "$(decision 'timeout -k 5 60 gh pr merge 12')"
expect 'a merge behind nice is denied' deny "$(decision 'nice -n 5 gh pr merge 12')"
expect 'a merge inside sh -c is denied' deny "$(decision "sh -c 'gh pr merge 12'")"
expect 'a merge inside bash -lc is denied' deny "$(decision "bash -lc \"cd $other && gh pr merge 3\"")"
expect 'a merge inside bash with long options is denied' deny "$(decision "bash --norc --rcfile /dev/null -c 'gh pr merge 12'")"
expect 'a merge inside bash with -o is denied' deny "$(decision "bash -o pipefail -c 'gh pr merge 12'")"
expect 'a merge inside bash with combined flags is denied' deny "$(decision "bash -euo pipefail -c 'gh pr merge 12'")"
expect 'a merge inside sh -ec is denied' deny "$(decision "sh -ec 'gh pr merge 12'")"
expect 'a merge with repository flags before merge is denied' deny "$(decision 'gh pr -R acme/other merge 3')"
expect 'a merge after another command is denied' deny "$(decision 'gh pr view 12 && gh pr merge 12')"
expect 'merging through the API is denied' deny "$(decision 'gh api -X PUT repos/acme/shop/pulls/12/merge')"
expect 'merging through the API with placeholders is denied' deny "$(decision 'gh api --method=PUT repos/{owner}/{repo}/pulls/12/merge -f merge_method=squash')"
expect 'merging through the full API URL is denied' deny "$(decision 'gh api -X PUT https://api.github.com/repos/acme/shop/pulls/12/merge')"
expect 'merging through GraphQL is denied' deny "$(decision "gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'")"
expect 'enabling auto-merge through GraphQL is denied' deny "$(decision "gh api graphql -F query='mutation { enablePullRequestAutoMerge(input: {pullRequestId: \"x\"}) { clientMutationId } }'")"
expect 'a GraphQL query is left alone' none "$(decision "gh api graphql -f query='query { viewer { login } }'")"
expect 'merging branches through the API is denied' deny "$(decision 'gh api repos/acme/shop/merges -f base=trunk -f head=feature')"
expect 'merging branches through the API with POST is denied' deny "$(decision 'gh api -X POST repos/acme/shop/merges --input body.json')"
expect 'reading the merge status through the API is left alone' none "$(decision 'gh api repos/acme/shop/pulls/12/merge')"

printf 'acme/shop\n' >"$allowed"
expect 'an allowed repository merges headless' none "$(decision 'gh pr merge 12')"
expect 'a repository flag before merge decides' none "$(decision 'gh pr --repo acme/shop merge 3')"
expect 'an allowed repository merges through the API' none "$(decision 'gh api -X PUT repos/{owner}/{repo}/pulls/12/merge')"
expect 'the -R repository decides' deny "$(decision 'gh pr merge 12 -R acme/other')"
expect 'GH_REPO decides' deny "$(decision 'GH_REPO=acme/other gh pr merge 12')"
expect 'an exported GH_REPO decides' deny "$(decision 'export GH_REPO=acme/other; gh pr merge 12')"
expect 'a pull request URL names its repository' deny "$(decision 'gh pr merge https://github.com/acme/other/pull/3')"
expect 'the cd target decides' deny "$(decision "cd $other && gh pr merge 3")"
expect 'the API path decides' deny "$(decision 'gh api -X PUT repos/acme/other/pulls/3/merge')"
git -C "$shop" remote add upstream git@github.com:acme/base.git
git -C "$shop" config remote.upstream.gh-resolved base
expect 'the gh default repository decides' deny "$(decision 'gh pr merge 12')"
printf 'acme/base\n' >"$allowed"
expect 'an allowed gh default repository merges headless' none "$(decision 'gh pr merge 12')"
git -C "$shop" config remote.upstream.gh-resolved acme/fork-base
expect 'a gh default repository named in full decides' deny "$(decision 'gh pr merge 12')"
printf 'acme/fork-base\n' >"$allowed"
expect 'an allowed gh default repository named in full merges headless' none "$(decision 'gh pr merge 12')"
expect 'API placeholders use the gh default repository named in full' none "$(decision 'gh api -X PUT repos/{owner}/{repo}/pulls/12/merge')"
git -C "$shop" remote remove upstream
rm "$allowed"

expect 'a headless push to the default branch is denied' deny "$(decision 'git push origin HEAD:trunk')"
expect 'a forced push to the default branch is denied' deny "$(decision 'git push --force origin HEAD:refs/heads/trunk')"
expect 'deleting the default branch is denied' deny "$(decision 'git push origin :trunk')"
expect 'pushing the default branch by name is denied' deny "$(decision 'git push origin +trunk')"
expect 'pushing every branch is denied' deny "$(decision 'git push --all origin')"
expect 'a bare push from the default branch is denied' deny "$(decision 'git push')"
expect 'a push with redirects is denied' deny "$(decision 'git push origin HEAD:trunk >/dev/null 2>&1')"
expect 'redirects are not read as refspecs' none "$(decision 'git push origin HEAD:develop 2>&1')"
expect 'pushing tags alone is left alone' none "$(decision 'git push --tags')"
expect 'pushing tags to a remote is left alone' none "$(decision 'git push origin --tags')"
expect 'a dry run is left alone' none "$(decision 'git push --dry-run origin HEAD:trunk')"
expect 'deleting the default branch with --delete is denied' deny "$(decision 'git push --delete origin trunk')"
expect 'a push hidden after another command is denied' deny "$(decision 'gh pr merge 12 --auto || git push --force origin HEAD:trunk')"
expect 'the default branch comes from the pushed repository' deny "$(decision "git -C $other push origin HEAD:develop")"
expect 'repeated git -C options resolve in turn' deny "$(decision "git -C $other -C . push origin HEAD:develop")"
expect 'a branch named like another default branch is left alone' none "$(decision 'git push origin HEAD:develop')"
git -C "$shop" switch -q -c release --track origin/trunk
expect 'a bare push that push.default sends to the default branch is denied' deny "$(decision 'git -c push.default=upstream push')"
git -C "$shop" config push.default upstream
expect 'push.default from the repository decides' deny "$(decision 'git push')"
git -C "$shop" config push.default current
expect 'a bare push that push.default sends to another branch is left alone' none "$(decision 'git push')"
git -C "$shop" config --unset push.default
git -C "$shop" switch -q -c feature
expect 'a bare push from a feature branch is left alone' none "$(decision 'git push')"
expect 'a redirect target is not read as a refspec' none "$(decision 'git push origin HEAD:feature > trunk')"
expect 'a redirect is not read as the remote' none "$(decision 'git push >/dev/null 2>&1')"
expect 'a feature branch push is left alone' none "$(decision 'git push -u origin feature')"
expect 'an interactive push is left to the permission flow' none "$(CLAUDE_CODE_ENTRYPOINT=cli decision 'git push origin HEAD:trunk')"
printf 'acme/shop\n' >"$allowed"
expect 'an allowed repository pushes to its default branch headless' none "$(decision 'git push origin HEAD:trunk')"
rm "$allowed"
expect 'an unresolvable default branch is denied' deny "$(PATH="$gh_stub:$PATH" decision 'git push origin HEAD:work' "$bare")"

expect 'python is not started for an interactive session' '' "$(CLAUDE_CODE_ENTRYPOINT=cli PATH="$python_stub:$PATH" run 'gh pr merge 12')"
expect 'python is not started when only the folder says merge' '' "$(PATH="$python_stub:$PATH" run 'ls' "$temporary_root/merge")"
expect 'python is started for a headless merge' python-started "$(PATH="$python_stub:$PATH" run 'gh pr merge 12')"
expect 'python is started for a headless push' python-started "$(PATH="$python_stub:$PATH" run 'git push')"

if ((failures > 0)); then
  exit 1
fi

printf 'merge-gate tests passed\n'
