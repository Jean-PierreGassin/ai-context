#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-block-rex-new-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly payload_copy="$temporary_root/agents with space"
readonly hook="$payload_copy/hooks/block-rex-new.sh"
readonly helper="$payload_copy/skills/dispatch-session/scripts/agent-tab.py"
readonly python_stub="$temporary_root/python-stub"
readonly outside="$temporary_root/outside"
export HOME="$temporary_root/home"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"

mkdir -p "$payload_copy" "$python_stub" "$HOME" "$XDG_CONFIG_HOME/agents" "$outside"
cp -R "$repository_root/resources/payload/.agents/." "$payload_copy/"
cat >"$python_stub/python3" <<'EOF'
#!/bin/sh
echo python-started
EOF
chmod +x "$python_stub/python3"

seat_map="$temporary_root/repositories/seat-map"
git init -q "$seat_map"
git -C "$seat_map" -c user.name=test -c user.email=test@example.com commit -q --allow-empty -m init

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
  jq -n --arg command "$1" --arg cwd "${2:-$seat_map}" \
    '{session_id: "session", cwd: $cwd, tool_name: "Bash", tool_input: {command: $command}}' | sh "$hook"
}

decision() {
  run "$@" | jq -r '.hookSpecificOutput | "\(.permissionDecision): \(.permissionDecisionReason)"'
}

helper_physical="$(cd "$(dirname "$helper")" && pwd -P)/agent-tab.py"
reason="Open agents with \`python3 '$helper_physical' <dir> <label> -- <command>\` so they share the Seat-Map session."

denied() {
  expect "$1 is denied" "deny: $reason" "$(decision "$@")"
}

allowed() {
  expect "$1 is allowed" '' "$(run "$@")"
}

skipped() {
  expect "$1 never starts Python" '' "$(PATH="$python_stub:$PATH" run "$1")"
}

denied 'rex new "ABC-211 - Search - tuning"'
denied 'rex new'
denied 'rex new --json -- claude'
denied "rex new -c '$seat_map' review" "$outside"
denied "rex new --cwd '$seat_map' review" "$outside"
denied "rex new --cwd='$seat_map' review" "$outside"
denied "rex new -c seat-map review" "$temporary_root/repositories"
denied "cd '$seat_map' && rex new review" "$outside"
denied 'rex session new review'
denied '/opt/rex/bin/rex new review'
denied 'env TERM=xterm rex new review'
denied 'command rex new review'
denied 'sh -c "rex new review"'
denied 'bash -lc "git status && rex new review"'
denied 'git status; rex new review'
denied "rex -C main-client new review"
denied "$(printf 'rex new \\\n  review')"

allowed 'rex new review' "$outside"
allowed "rex new -c '$outside' review"
allowed 'rex -S build-host new review'
allowed 'rex --server=build-host new review'
allowed 'rex window new -s session:01a review'
allowed 'rex ls'
allowed 'rex session list --json'
allowed 'echo "rex new review"'
allowed "git commit -m 'never rex new'"
allowed "python3 '$helper' . 'Bug fix - x' -- claude"

skipped 'git status'
skipped 'rex ls'
skipped 'grep -rn renew .'

expect 'the guard writes nothing to the home folder' '' "$(find "$HOME" -mindepth 1)"

if ((failures > 0)); then
  exit 1
fi

printf 'block-rex-new tests passed\n'
