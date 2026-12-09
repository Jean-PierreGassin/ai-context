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
readonly session_dir="$temporary_root/project"
readonly transcript="$session_dir/session.jsonl"
readonly subagent_transcript="$session_dir/session/subagents/agent-helper.jsonl"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export CLAUDE_CODE_ENTRYPOINT=cli

mkdir -p "$XDG_CONFIG_HOME/agents" "$(dirname "$subagent_transcript")"
git init -q "$shop"
git -C "$shop" remote add origin git@github.com:acme/shop.git
git init -q "$other"
git -C "$other" remote add origin https://github.com/acme/other.git

failures=0

expect() {
  local label="$1" expected="$2" actual="$3"

  if [[ "$actual" == "$expected" ]]; then
    return
  fi

  printf 'FAIL %s:\n  expected %s\n  got      %s\n' "$label" "$expected" "$actual" >&2
  failures=$((failures + 1))
}

prompt() {
  jq -nc --arg text "$1" '{type: "user", message: {role: "user", content: $text}}'
}

say() {
  prompt "$1" >>"$transcript"
  jq -nc '{type: "assistant", message: {content: [{type: "text", text: "On it."}]}}' >>"$transcript"
}

decision() {
  local command="$1" path="${2:-$transcript}" agent="${3:-}"
  jq -nc --arg command "$command" --arg path "$path" --arg cwd "$shop" --arg agent "$agent" \
    '{session_id: "session", agent_id: $agent, transcript_path: $path, cwd: $cwd, tool_name: "Bash", tool_input: {command: $command}}' \
    | sh "$hook" | jq -rs '.[0].hookSpecificOutput.permissionDecision // "none"'
}

: >"$transcript"
say 'Please do both and merge them.'
expect 'an explicit request to merge allows the merge' allow "$(decision 'gh pr merge 12 --squash')"
expect 'a merge behind a wrapper is still decided' allow "$(decision 'env GH_TOKEN=x gh pr merge 12')"
expect 'other gh commands are left alone' none "$(decision 'gh pr view 12')"

say 'Push it and keep merging until everything is done.'
expect 'a standing request to keep merging allows the merge' allow "$(decision 'gh pr merge 12')"
say "Please push that change up and ensure it's merged."
expect 'a request to make sure it is merged allows the merge' allow "$(decision 'gh pr merge 12')"
say '1370 merged'
expect 'a report that something merged is not a request' ask "$(decision 'gh pr merge 12')"

for question in 'Should we merge it?' 'Can we merge it now?' 'Should I merge it' 'Are we ready to merge?' 'Is it ready to merge?' \
  'Looks good. Do we merge it now' 'Merge it?'; do
  say "$question"
  expect "a question asks: $question" ask "$(decision 'gh pr merge 12')"
done
for instruction in 'Yes, merge it in.' 'Do both and merge them.' 'do it all in one go, check it and merge it in.' 'Looks good. Can you check CI? Then merge it.' \
  'Is that a flaky test? Can you just fix it and merge it in please?' 'Okay, could you merge that and install it globally?' \
  'fix 10067 and then merge it in, these are all non behaviour changing changes right?' 'Ok, can you merge it in' 'Would you merge it once CI is green'; do
  say "$instruction"
  expect "an instruction allows: $instruction" allow "$(decision 'gh pr merge 12')"
done

say "Fix the tests, but don't merge yet."
expect 'a negated request asks' ask "$(decision 'gh pr merge 12')"
say "Fix the tests, but don’t merge it yet."
expect 'a negation with a typographic apostrophe asks' ask "$(decision 'gh pr merge 12')"
say "Push it and make sure it’s merged."
expect 'a typographic apostrophe still reads as a request' allow "$(decision 'gh pr merge 12')"
say 'Run the suite before merging.'
expect 'merging named as a later step asks' ask "$(decision 'gh pr merge 12')"
say 'Merge main into the branch and rerun the tests.'
expect 'merging trunk into a branch is not a request to merge the pull request' ask "$(decision 'gh pr merge 12')"
say '[Request interrupted by user]'
expect 'an interruption is not a prompt' ask "$(decision 'gh pr merge 12')"

printf 'acme/shop\n' >"$XDG_CONFIG_HOME/agents/merge-allowed"
expect 'an allowed repository merges without a prompt' allow "$(decision 'gh pr merge 12')"
expect 'the -R repository decides' ask "$(decision 'gh pr merge 12 -R acme/other')"
expect 'a pull request URL names its repository' ask "$(decision 'gh pr merge https://github.com/acme/other/pull/3')"
expect 'the cd target decides' ask "$(decision "cd $other && gh pr merge 3")"
printf 'acme/other\n' >"$XDG_CONFIG_HOME/agents/merge-allowed"
expect 'an allowed cd target merges without a prompt' allow "$(decision "cd $other && gh pr merge 3")"
rm "$XDG_CONFIG_HOME/agents/merge-allowed"

expect 'a headless session without a request is denied' deny "$(CLAUDE_CODE_ENTRYPOINT=sdk-cli decision 'gh pr merge 12')"
expect 'a headless denial says why' "Merging is the user's call. Ask them first." "$(
  jq -nc --arg path "$transcript" --arg cwd "$shop" '{session_id: "session", transcript_path: $path, cwd: $cwd, tool_name: "Bash", tool_input: {command: "gh pr merge 12"}}' \
    | CLAUDE_CODE_ENTRYPOINT=sdk-cli sh "$hook" | jq -r '.hookSpecificOutput.permissionDecisionReason'
)"

say 'Ship it: merge it in.'
prompt 'Fix the failing check on PR 12.' >"$subagent_transcript"
expect 'a subagent inherits the parent session'"'"'s request' allow "$(decision 'gh pr merge 12' "$subagent_transcript" helper)"
say 'Thanks, that is all for now.'
expect 'a subagent asks when the parent session did not ask to merge' ask "$(decision 'gh pr merge 12' "$subagent_transcript" helper)"

if ((failures > 0)); then
  exit 1
fi

printf 'merge-gate tests passed\n'
