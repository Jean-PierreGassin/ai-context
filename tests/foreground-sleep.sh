#!/usr/bin/env bash
# shellcheck disable=SC2016 # commands under test hold literal shell expansions
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-foreground-sleep-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/foreground-sleep.sh"
export XDG_STATE_HOME="$temporary_root/state"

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
  local command="$1" background="${2:-false}"

  jq -nc --arg command "$command" --argjson background "$background" \
    '{session_id: "test", cwd: "/", hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $command, run_in_background: $background}}' \
    | sh "$hook"
}

readonly denied='"deny".*run_in_background.*Monitor with an until-loop'

expect 'a long sleep is denied' "$denied" "$(check 'sleep 5')"
expect 'a sleep before a check is denied' "$denied" "$(check 'sleep 30; cat out.log')"
expect 'a sleep in minutes is denied' "$denied" "$(check 'sleep 2m && gh pr checks 7')"
expect 'a sleep of unknown length is denied' "$denied" "$(check 'sleep "$delay"')"
expect 'a short sleep in an until loop is denied' "$denied" "$(check 'until test -f done.txt; do sleep 1; done')"
expect 'a short sleep in a while loop is denied' "$denied" "$(check 'while ! curl -sf localhost:8000; do sleep 0.5; done')"
expect 'a sleep inside sh -c is denied' "$denied" "$(check "sh -c 'sleep 10'")"
expect 'a sleep behind timeout is denied' "$denied" "$(check 'timeout 60 sleep 20')"
expect 'chained short sleeps are denied' "$denied" "$(check 'sleep 1; sleep 1; cat out.log')"

expect 'a short sleep is allowed' '^$' "$(check 'sleep 1')"
expect 'a short sleep between commands is allowed' '^$' "$(check 'sleep 0.5 && echo ready')"
expect 'a background wait is allowed' '^$' "$(check 'sleep 60; echo done' true)"
expect 'sleep as an argument is allowed' '^$' "$(check 'echo sleep 30')"
expect 'a search for sleep is allowed' '^$' "$(check "git log --grep 'sleep 5'")"
expect 'a loop without sleep is allowed' '^$' "$(check 'for f in a b; do echo "$f"; done')"
expect 'a short sleep in a for loop is allowed' '^$' "$(check 'for f in a b; do echo "$f"; sleep 1; done')"
expect 'a short sleep after a while loop is allowed' '^$' "$(check 'while read -r f; do echo "$f"; done < list; sleep 1')"
expect 'a sleep in a backgrounded subshell is allowed' '^$' "$(check '( sleep 10; kill "$pid" ) & wait')"
expect 'a backgrounded sleep is allowed' '^$' "$(check 'sleep 30 & echo started')"
expect 'a short sleep with a redirect is allowed' '^$' "$(check 'sleep 1 2>/dev/null')"

if ((failures > 0)); then
  exit 1
fi

printf 'foreground-sleep tests passed\n'
