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
readonly failing_python="$temporary_root/failing-python"
readonly triggers="$temporary_root/config/agents/review-triggers"
readonly ask_reason='Posting a comment as the user needs their approval.'
export HOME="$temporary_root/home"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"

mkdir -p "$HOME" "$XDG_CONFIG_HOME/agents" "$python_stub" "$failing_python"
printf '#!/bin/sh\necho python-started\n' >"$python_stub/python3"
printf '#!/bin/sh\nexit 1\n' >"$failing_python/python3"
chmod +x "$python_stub/python3" "$failing_python/python3"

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
  expect "$1 asks" ask "$(decision "$1")"
}

silent() {
  expect "$1 is left alone" none "$(decision "$1")"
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
expect 'the ask says why' "$ask_reason" \
  "$(run "gh pr comment 12 --body 'Looks good'" | jq -r '.hookSpecificOutput.permissionDecisionReason')"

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
asks "xargs gh pr comment 12 --body"
asks "/tmp/gh pr comment 12 --body '@coderabbitai review'"
asks "gh pr -R acme/shop comment 12 --body '@coderabbitai review'"
# shellcheck disable=SC2016 # the hook must see the unexpanded text an agent sends
asks 'echo "$(gh pr comment 12 --body hi)"'
asks "echo \`gh pr comment 12 --body hi\`"
asks "echo \"sent \`gh pr comment 12 --body hi\`\""
asks "eval \"gh pr comment 12 --body hi\""
asks "$(printf "bash <<'EOF'\ngh pr comment 12 --body hi\nEOF")"
asks 'bash <<< "gh pr comment 12 --body hi"'
asks "g\"\"h pr com''ment 12 --body hi"
asks "g\\h pr comm\\ent 12 --body hi"
asks "$(printf "gh pr comment --body '@coderabbitai review'\r#'Approved, ship it'")"
asks "$(printf "gh pr comment --body '@coderabbitai review'\r12")"
asks "$(printf "gh pr comment 12\t--body '@coderabbitai review'")"
asks "$(printf "gh pr comment 12 --body '@coderabbitai review'\v#x")"
asks "stdbuf -oL gh pr comment 12 --body '@coderabbitai review'"
asks 'stdbuf -o L gh pr comment 12 --body hi'
asks 'caffeinate -i gh pr comment 12 --body hi'
asks 'caffeinate -t 60 gh pr comment 12 --body hi'
asks 'xargs -n 1 gh pr comment 12 --body'
asks 'xargs --max-args 1 gh pr comment 12 --body'
asks "g\$'h' pr comment 12 --body hi"
asks "gh pr co\$'m'ment 12 --body hi"

silent 'gh pr view 12 --comments'
silent 'gh pr list --search comment'
silent "gh pr review 12 --body '@coderabbitai review'"
silent "gh issue comment 12 --body '@coderabbitai review'"
silent "git commit -m 'Explain gh pr comment in the docs'"
silent 'grep -rn "gh pr comment" docs'
silent 'ls'

printf '# review bots\n\n/review\n' >"$triggers"
allowed "gh pr comment 12 --body '/review'"
asks "gh pr comment 12 --body '@coderabbitai review'"
asks "gh pr comment 12 --body '# review bots'"
: >"$triggers"
asks "gh pr comment 12 --body '@coderabbitai review'"
printf '\377\376@coderabbitai review\n' >"$triggers"
asks "gh pr comment 12 --body '@coderabbitai review'"
expect 'a crash is logged' crashed "$(tail -n 1 "$XDG_STATE_HOME/agents/hook-health/runs.jsonl" | jq -r '.outcome')"
silent 'gh pr view 12 --comments'
rm "$triggers"

expect 'a failing python asks' ask \
  "$(PATH="$failing_python:$PATH" run "gh pr comment 12 --body '@coderabbitai review'" | jq -r '.hookSpecificOutput.permissionDecision')"
expect 'a failing python says why' "$ask_reason" \
  "$(PATH="$failing_python:$PATH" run "gh pr comment 12 --body 'Looks good'" | jq -r '.hookSpecificOutput.permissionDecisionReason')"
expect 'python is not started without gh' '' "$(PATH="$python_stub:$PATH" run 'grep -rn comment docs')"
expect 'python is not started without comment' '' "$(PATH="$python_stub:$PATH" run 'gh pr view 12')"
expect 'python is started for a comment' python-started "$(PATH="$python_stub:$PATH" run "gh pr comment 12 --body '@coderabbitai review'")"
expect 'python is started for a quoted-apart comment' python-started "$(PATH="$python_stub:$PATH" run "g''h pr com\"\"ment 12 --body hi")"
expect 'python is started for an ANSI-C quoted gh' python-started "$(PATH="$python_stub:$PATH" run "g\$'h' pr comment 12 --body hi")"
expect 'python is started for an ANSI-C quoted comment' python-started "$(PATH="$python_stub:$PATH" run "gh pr co\$'m'ment 12 --body hi")"
expect 'python is started for a comment split by a line continuation' python-started \
  "$(PATH="$python_stub:$PATH" run "$(printf 'gh pr com\\\nment 12 --body hi')")"
expect 'the hook writes nothing to the home folder' '' "$(find "$HOME" -mindepth 1)"

if ((failures > 0)); then
  exit 1
fi

printf 'review-trigger tests passed\n'
