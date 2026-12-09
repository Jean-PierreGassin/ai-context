#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-review-trigger-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/review-trigger.sh"
readonly python_stub="$temporary_root/python-stub"
readonly triggers="$temporary_root/config/agents/review-triggers"
export HOME="$temporary_root/home"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"

mkdir -p "$HOME" "$XDG_CONFIG_HOME/agents" "$python_stub"
printf '#!/bin/sh\necho python-started\n' >"$python_stub/python3"
chmod +x "$python_stub/python3"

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
  jq -nc --arg command "$1" --arg cwd "$temporary_root" \
    '{session_id: "session", cwd: $cwd, tool_name: "Bash", tool_input: {command: $command}}' | sh "$hook"
}

decision() {
  run "$1" | jq -rs '.[0].hookSpecificOutput.permissionDecision // "none"'
}

allowed() {
  expect "$1 is allowed" allow "$(decision "$1")"
}

asks() {
  expect "$1 keeps the prompt" none "$(decision "$1")"
}

allowed "gh pr comment 12 --body '@coderabbitai review'"
allowed 'gh pr comment 12 --body "@coderabbitai review"'
allowed "gh pr comment 12 -b '@coderabbitai full review'"
allowed "gh pr comment https://github.com/acme/shop/pull/12 --body '@coderabbitai review'"
allowed "gh pr comment 12 -R acme/shop --body '@coderabbitai review'"
allowed "gh pr comment --repo=acme/shop --body='@coderabbitai review' 12"
allowed "gh pr comment --body '@coderabbitai review'"
expect 'the allow says why' 'The comment is a configured review trigger.' \
  "$(run "gh pr comment 12 --body '@coderabbitai review'" | jq -r '.hookSpecificOutput.permissionDecisionReason')"

asks "gh pr comment 12 --body 'Looks good to me'"
asks "gh pr comment 12 --body '@coderabbitai review please'"
asks "gh pr comment 12 --body ' @coderabbitai review'"
asks "gh pr comment 12 --body '@coderabbitai'"
asks 'gh pr comment 12 --body-file review.txt'
asks 'gh pr comment 12 -F review.txt'
asks "gh pr comment 12 --edit-last --body '@coderabbitai review'"
asks "gh pr comment 12 --web --body '@coderabbitai review'"
asks "gh pr comment 12 --body 'Looks good' --body '@coderabbitai review'"
asks "gh pr comment 12 -b '@coderabbitai review' -b '@coderabbitai review'"
asks "gh pr comment 12 13 --body '@coderabbitai review'"
asks "gh pr comment feature-branch --body '@coderabbitai review'"
asks "gh pr comment '#12' --body '@coderabbitai review'"
asks "gh pr comment https://github.com/acme/shop/pull/12?x=1 --body '@coderabbitai review'"
asks "gh pr comment 12 -R 'acme/shop extra' --body '@coderabbitai review'"
asks "gh pr comment 12 --body '@coderabbitai review' -R"
asks "gh pr comment 12 -R acme/shop -R acme/other --body '@coderabbitai review'"
asks 'gh pr comment 12'
asks "gh pr comment 12 --body '@coderabbitai review'; rm -rf build"
asks "gh pr comment 12 --body '@coderabbitai review' && gh pr comment 12 --body 'Looks good'"
asks "gh pr view 12 && gh pr comment 12 --body '@coderabbitai review'"
asks "gh pr comment 12 --body '@coderabbitai review' | tee out"
asks "gh pr comment 12 --body '@coderabbitai review' > out"
asks "$(printf "gh pr comment 12 --body '@coderabbitai review'\nrm -rf build")"
asks "cd /tmp && gh pr comment 12 --body '@coderabbitai review'"
asks "(gh pr comment 12 --body '@coderabbitai review')"
# shellcheck disable=SC2016 # the hook must see the unexpanded text an agent sends
asks 'gh pr comment 12 --body "$(cat review.txt)"'
# shellcheck disable=SC2016 # the hook must see the unexpanded text an agent sends
asks 'gh pr comment 12 --body "@coderabbitai review$(cat extra)"'
# shellcheck disable=SC2016 # the hook must see the unexpanded text an agent sends
asks 'gh pr comment "$PR" --body "@coderabbitai review"'
asks "gh pr comment \`echo 12\` --body '@coderabbitai review'"
asks 'gh pr comment 12 --body "@coderabbitai \review"'
asks "gh pr comment 12 --body \$'@coderabbitai review'"
asks "sh -c \"gh pr comment 12 --body '@coderabbitai review'\""
asks "bash -lc \"gh pr comment 12 --body '@coderabbitai review'\""
asks "env GH_TOKEN=x gh pr comment 12 --body '@coderabbitai review'"
asks "GH_REPO=acme/other gh pr comment 12 --body '@coderabbitai review'"
asks "command gh pr comment 12 --body '@coderabbitai review'"
asks "timeout 5 gh pr comment 12 --body '@coderabbitai review'"
asks "/tmp/gh pr comment 12 --body '@coderabbitai review'"
asks "gh pr review 12 --body '@coderabbitai review'"
asks "gh issue comment 12 --body '@coderabbitai review'"
asks "gh pr -R acme/shop comment 12 --body '@coderabbitai review'"

printf '# review bots\n\n/review\n' >"$triggers"
allowed "gh pr comment 12 --body '/review'"
asks "gh pr comment 12 --body '@coderabbitai review'"
asks "gh pr comment 12 --body '# review bots'"
: >"$triggers"
asks "gh pr comment 12 --body '@coderabbitai review'"
printf '\377\376@coderabbitai review\n' >"$triggers"
asks "gh pr comment 12 --body '@coderabbitai review'"
expect 'a crash is logged, not allowed' crashed "$(tail -n 1 "$XDG_STATE_HOME/agents/hook-health/runs.jsonl" | jq -r '.outcome')"
rm "$triggers"

expect 'python is not started for other commands' '' "$(PATH="$python_stub:$PATH" run 'gh pr view 12')"
expect 'python is started for a comment' python-started "$(PATH="$python_stub:$PATH" run "gh pr comment 12 --body '@coderabbitai review'")"
expect 'the hook writes nothing to the home folder' '' "$(find "$HOME" -mindepth 1)"

if ((failures > 0)); then
  exit 1
fi

printf 'review-trigger tests passed\n'
