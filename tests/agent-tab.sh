#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-agent-tab-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly install_root="$temporary_root/install root"
readonly claude_helper="$install_root/.claude/skills/dispatch-session/scripts/agent-tab.py"
readonly stub_bin="$temporary_root/stub-bin"
readonly rex_calls="$temporary_root/rex-calls"
readonly repositories="$temporary_root/repositories"
readonly outside="$temporary_root/outside"
export HOME="$temporary_root/home"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"
export REX_STUB_CALLS="$rex_calls"
export REX_STUB_SESSIONS="$temporary_root/sessions.json"
export REX_STUB_FAIL=
export REX_STUB_DELAY=

mkdir -p "$install_root/.agents" "$install_root/.claude/skills" "$stub_bin" "$HOME" "$XDG_CONFIG_HOME/agents" "$outside"
cp -R "$repository_root/resources/payload/.agents/." "$install_root/.agents/"
cp -R "$repository_root/resources/payload/.agents/skills/dispatch-session" "$install_root/.claude/skills/"

cat >"$stub_bin/rex" <<'EOF'
#!/bin/sh
if [ "$1 $2" = "session list" ]; then
  [ -z "$REX_STUB_DELAY" ] || sleep "$REX_STUB_DELAY"
  cat "$REX_STUB_SESSIONS"
  exit 0
fi
printf '%s\n' "$*" >>"$REX_STUB_CALLS"
case "$1" in "$REX_STUB_FAIL")
  echo "rex refused $1" >&2
  exit 1
  ;;
esac
if [ "$1" = new ] && [ -n "$REX_STUB_DELAY" ]; then
  jq --arg id "session:created-$$" --arg label "$2" '.sessions += [{session_id: $id, label: $label}]' "$REX_STUB_SESSIONS" >"$REX_STUB_SESSIONS.$$"
  mv "$REX_STUB_SESSIONS.$$" "$REX_STUB_SESSIONS"
fi
if [ "$1" = new ]; then
  printf '{"session_id":"session:created","initial_windows":[{"window_id":"window:first","block_ids":["block:first"]}]}\n'
else
  printf '{"window_id":"window:added","block_ids":["block:added"]}\n'
fi
EOF
chmod +x "$stub_bin/rex"

readonly claude_calls="$temporary_root/claude-calls"
export CLAUDE_STUB_CALLS="$claude_calls"
export CLAUDE_STUB_REPLY=
export CLAUDE_STUB_STATUS=0

cat >"$stub_bin/claude" <<'EOF'
#!/bin/sh
printf '%s\n' "$PWD" "$@" >"$CLAUDE_STUB_CALLS"
printf '%s\n' "$CLAUDE_STUB_REPLY"
exit "$CLAUDE_STUB_STATUS"
EOF
chmod +x "$stub_bin/claude"

git init -q "$repositories/seat-map"
git -C "$repositories/seat-map" -c user.name=test -c user.email=test@example.com commit -q --allow-empty -m init
git -C "$repositories/seat-map" worktree add -q "$repositories/worktrees/fix-rounding" -b fix-rounding
printf '<img src="logo.png">\n\n# Seat map\n\nSeat maps\nfor venues.\n\n## Setup\n' >"$repositories/seat-map/README.md"

failures=0

expect() {
  local label="$1" expected="$2" actual="$3"

  if [[ "$actual" == "$expected" ]]; then
    return
  fi

  printf 'FAIL %s%s:\n  expected %s\n  got      %s\n' "${copy:+$copy: }" "$label" "$expected" "$actual" >&2
  failures=$((failures + 1))
}

sessions() {
  printf '%s' "$1" >"$REX_STUB_SESSIONS"
}

open_tab() {
  local status=0 output

  : >"$rex_calls"
  output="$(PATH="$stub_bin:$PATH" python3 "$helper" "$@" 2>&1)" || status=$?
  printf '%s\n%s' "$status" "$output"
}

calls() {
  cat "$rex_calls"
}

physical() {
  (cd "$1" && pwd -P)
}

seat_map="$(physical "$repositories/seat-map")"
fix_rounding="$(physical "$repositories/worktrees/fix-rounding")"
outside_folder="$(physical "$outside")"

helper_cases() {
  sessions '{"sessions":[
    {"session_id":"session:01a","label":"Seat-Map"},
    {"session_id":"session:01c","label":"Seat-Map"},
    {"session_id":"session:01b","label":"Seat-Map"},
    {"session_id":"session:01d","label":"Seat-Map work"},
    {"session_id":"session:01e","label":"seat-map"}]}'
  expect 'a tab opens in the newest session labelled exactly with the area' $'0\nsession:01c window:added' \
    "$(open_tab "$seat_map" 'Bug fix - invoice rounding' -- claude --model sonnet)"
  expect 'the tab is labelled, runs the command in the folder and keeps focus where it was' \
    "window new -s session:01c --focus=false --cwd $seat_map --json Bug fix - invoice rounding -- claude --model sonnet" "$(calls)"

  expect 'a worktree opens a tab in its main checkout area' $'0\nsession:01c window:added' \
    "$(open_tab "$fix_rounding" 'Feature - row labels' -- claude)"
  expect 'the worktree tab starts in the worktree' \
    "window new -s session:01c --focus=false --cwd $fix_rounding --json Feature - row labels -- claude" "$(calls)"

  expect 'a relative folder is resolved' $'0\nsession:01c window:added' "$(cd "$repositories" && open_tab seat-map 'Docs - setup' -- claude)"
  expect 'the relative folder is passed as an absolute path' \
    "window new -s session:01c --focus=false --cwd $seat_map --json Docs - setup -- claude" "$(calls)"

  sessions '{"sessions":[{"session_id":"session:01d","label":"Seat-Map work"}]}'
  expect 'without an area session, one is created labelled with the area' $'0\nsession:created window:first' \
    "$(open_tab "$seat_map" 'Bug fix - invoice rounding' -- claude)"
  expect 'the new area session starts with the tab' \
    "new Seat-Map --window Bug fix - invoice rounding --cwd $seat_map --json -- claude" "$(calls)"

  printf 'Storefront: %s/seat-*\n' "$repositories" >"$XDG_CONFIG_HOME/agents/session-name"
  sessions '{"sessions":[{"session_id":"session:01f","label":"Storefront"}]}'
  expect 'the area list decides the area' $'0\nsession:01f window:added' "$(open_tab "$seat_map" 'Spike - basket' -- claude)"
  rm "$XDG_CONFIG_HOME/agents/session-name"

  sessions '{"sessions":[{"session_id":"session:01a","label":"Seat-Map"}]}'
  expect 'outside a repository a session labelled with the tab label is created' $'0\nsession:created window:first' \
    "$(open_tab "$outside" 'Spike - notes' -- claude)"
  expect 'outside a repository the tab label names the session' "new Spike - notes --window Spike - notes --cwd $outside_folder --json -- claude" "$(calls)"

  expect 'a missing command is a usage error' '2' "$(open_tab "$seat_map" 'Bug fix - x' | head -n 1)"
  expect 'an empty command is a usage error' '2' "$(open_tab "$seat_map" 'Bug fix - x' -- | head -n 1)"
  expect 'an empty label is a usage error' '2' "$(open_tab "$seat_map" '' -- claude | head -n 1)"
  expect 'a folder that does not exist is refused' $'2\nnot a folder: '"$temporary_root/missing" \
    "$(open_tab "$temporary_root/missing" 'Bug fix - x' -- claude)"
  expect 'a usage error calls no rex' '' "$(calls)"

  expect 'a refused tab is reported' $'1\nrex refused window' "$(REX_STUB_FAIL=window open_tab "$seat_map" 'Bug fix - x' -- claude)"
}

picker_cases() {
  printf 'Storefront: %s\nNotes: %s\n' "$seat_map" "$outside_folder" >"$XDG_CONFIG_HOME/agents/session-name"
  sessions '{"sessions":[{"session_id":"session:01f","label":"Storefront"}]}'
  : >"$claude_calls"
  expect 'with a task, the tab opens in the folder the model picks' $'0\nsession:01f window:added' \
    "$(CLAUDE_STUB_REPLY="$seat_map" open_tab --task 'round the basket total' "$outside" 'round the basket total' -- claude)"
  expect 'the picked folder is where the agent starts' \
    "window new -s session:01f --focus=false --cwd $seat_map --json round the basket total -- claude" "$(calls)"
  expect 'the model sees each area folder and the task' 'yes' \
    "$(grep -qx "Storefront: $seat_map" "$claude_calls" && grep -qx "Notes: $outside_folder" "$claude_calls" && grep -qx 'Task: round the basket total' "$claude_calls" && echo yes)"
  expect 'the model reads what each folder is about from its readme' 'yes' "$(grep -qx '  About: Seat maps for venues.' "$claude_calls" && echo yes)"
  expect 'the model is told where the task was started' 'yes' "$(grep -qx "Started in: $outside_folder" "$claude_calls" && echo yes)"
  expect 'the model runs without tools or saved sessions' 'yes' \
    "$(grep -qx -- '--no-session-persistence' "$claude_calls" && grep -A1 -x -- '--tools' "$claude_calls" | tail -n 1 | grep -qx '' && echo yes)"
  expect 'the model runs outside any repository' 'yes' "$([[ "$(head -n 1 "$claude_calls")" != "$seat_map"* ]] && echo yes)"

  expect 'a folder the model made up falls back to the given folder' $'0\nsession:created window:first' \
    "$(CLAUDE_STUB_REPLY="$temporary_root" open_tab --task 'tidy notes' "$outside" 'tidy notes' -- claude)"
  expect 'the fallback is the given folder' "new tidy notes --window tidy notes --cwd $outside_folder --json -- claude" "$(calls)"

  : >"$claude_calls"
  expect 'an empty task opens the given folder' $'0\nsession:created window:first' \
    "$(CLAUDE_STUB_REPLY="$seat_map" open_tab --task '' "$outside" 'Claude' -- claude)"
  expect 'an empty task asks no model' '' "$(cat "$claude_calls")"

  expect 'a failed model call falls back to the given folder' $'0\nsession:01f window:added' \
    "$(CLAUDE_STUB_REPLY="$outside_folder" CLAUDE_STUB_STATUS=1 open_tab --task 'round totals' "$seat_map" 'round totals' -- claude)"

  rm "$XDG_CONFIG_HOME/agents/session-name"
  : >"$claude_calls"
  expect 'without configured areas the given folder is used' $'0\nsession:created window:first' \
    "$(CLAUDE_STUB_REPLY="$outside_folder" open_tab --task 'round totals' "$seat_map" 'round totals' -- claude)"
  expect 'without configured areas no model is asked' '' "$(cat "$claude_calls")"
}

for copy in .agents .claude; do
  helper="$install_root/$copy/skills/dispatch-session/scripts/agent-tab.py"
  helper_cases
  picker_cases
done
copy=

sessions '{"sessions":[]}'
for task in one two three four; do
  REX_STUB_DELAY=0.3 PATH="$stub_bin:$PATH" python3 "$claude_helper" "$seat_map" "Feature - $task" -- claude >/dev/null 2>&1 &
done
wait
expect 'concurrent dispatches share one area session' '1' "$(jq '[.sessions[] | select(.label == "Seat-Map")] | length' "$REX_STUB_SESSIONS")"
expect 'the other concurrent dispatches open tabs in it' '3' "$(grep -c '^window new -s session:created-' "$rex_calls")"
expect 'the only state is a lock file' 'lock' "$(ls "$XDG_STATE_HOME/agents/agent-tab")"

expect 'the helper keeps its state in the XDG state folder' 'yes' "$([[ -d "$XDG_STATE_HOME/agents/agent-tab" ]] && echo yes)"
expect 'the helper writes nothing to the home folder' '' "$(find "$HOME" -mindepth 1)"
expect 'the helper writes no bytecode into the install' '' "$(find "$install_root" -name __pycache__)"

if ((failures > 0)); then
  exit 1
fi

printf 'agent-tab tests passed\n'
