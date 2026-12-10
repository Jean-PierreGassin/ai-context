#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-block-rex-new-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly payload_copy="$temporary_root/install root/.agents"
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
reason="An agent started with \`rex new\` gets a session of its own. Open it with \`python3 '$helper_physical' <dir> <label> -- <agent command>\` so agents share the Seat-Map session."

denied() {
  expect "$1 is denied" "deny: $reason" "$(decision "$@")"
}

allowed() {
  expect "$1 is allowed" '' "$(run "$@")"
}

skipped() {
  expect "$1 never starts Python" '' "$(PATH="$python_stub:$PATH" run "$1")"
}

denied 'rex new "ABC-211 - Search - tuning" -- claude'
denied 'rex new --json -- claude --model sonnet'
denied 'rex new review -- codex'
denied 'rex new review -- /usr/local/bin/claude'
denied "rex new review -- zsh -i -c 'claude --model opus'"
denied 'rex new review -- env TERM=xterm codex'
denied 'rex new review -- claude -S not-a-server'
denied "rex new -c '$seat_map' review -- claude" "$outside"
denied "rex new --cwd '$seat_map' review -- claude" "$outside"
denied "rex new --cwd='$seat_map' review -- claude" "$outside"
denied "rex new -c seat-map review -- claude" "$temporary_root/repositories"
# shellcheck disable=SC2016 # the hook must see the unexpanded text an agent sends
denied 'rex new -c "$(pwd)/elsewhere" review -- claude'
# shellcheck disable=SC2016 # the hook must see the unexpanded text an agent sends
denied 'rex new -c "$UNSET_FOLDER" review -- claude'
denied "cd '$seat_map' && rex new review -- claude" "$outside"
denied 'rex session new review -- claude'
denied '/opt/rex/bin/rex new review -- claude'
denied 'env TERM=xterm rex new review -- claude'
denied 'command rex new review -- claude'
denied 'timeout 5 rex new review -- claude'
denied 'nice rex new review -- claude'
denied 'sh -c "rex new review -- claude"'
denied 'bash -o pipefail -c "rex new review -- claude"'
denied 'bash -lc "git status && rex new review -- claude"'
denied 'git status; rex new review -- claude'
denied 'rex -C main-client new review -- claude'
denied "$(printf 'rex new \\\n  review -- claude')"

allowed 'rex new review -- claude' "$outside"
allowed "rex new -c '$outside' review -- claude"
allowed 'rex new review'
allowed 'rex new dev -- npm run dev'
allowed 'rex new logs -- tail -f storage/logs/app.log'
allowed 'rex new search -- grep -rn "claude" docs'
allowed 'rex new dev -- npm run dev && claude --version'
allowed 'rex -S build-host new review -- claude'
allowed 'rex --server=build-host new review -- claude'
allowed 'rex new review -S build-host -- claude'
allowed 'rex new review --server build-host -- claude'
allowed 'rex window new -s session:01a review -- claude'
allowed 'rex ls'
allowed 'rex session list --json'
allowed 'echo "rex new review -- claude"'
allowed "git commit -m 'never rex new -- claude'"
allowed "python3 '$helper' . 'Bug fix - x' -- claude"

mkdir -p "$outside/tools"
printf 'Tooling: %s/tools # scripts kept outside any repository\n' "$outside" >"$XDG_CONFIG_HOME/agents/session-name"
expect 'an agent started in a listed folder outside any repository is denied' \
  "deny: ${reason/Seat-Map/Tooling}" "$(decision 'rex new review -- claude' "$outside/tools")"
allowed 'rex new review -- claude' "$outside"
rm "$XDG_CONFIG_HOME/agents/session-name"

skipped 'git status'
skipped 'rex ls'
skipped 'rex new dev -- npm run dev'
skipped 'grep -rn renew .'

expect 'the guard writes nothing to the home folder' '' "$(find "$HOME" -mindepth 1)"

if ((failures > 0)); then
  exit 1
fi

printf 'block-rex-new tests passed\n'
