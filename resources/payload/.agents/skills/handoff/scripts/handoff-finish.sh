#!/usr/bin/env bash
set -euo pipefail

CLAUDE_BIN="${HANDOFF_CLAUDE_BIN:-claude}"
JOBS_DIR="${HANDOFF_JOBS_DIR:-$HOME/.claude/jobs}"
WAIT_SECONDS="${HANDOFF_WAIT_SECONDS:-30}"
RETIRE_DELAY="${HANDOFF_RETIRE_DELAY:-20}"
PERMISSION_MODE="${HANDOFF_PERMISSION_MODE:-auto}"
SCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"

usage() {
  printf 'usage: handoff-finish.sh <command>\n' >&2
  printf '  lock <worktree> <new-title> <old-session-id>\n' >&2
  printf '  start <title> <model> <handoff-file> <old-session-id>\n' >&2
  printf '  retire <session-id>\n' >&2
  printf '  copy <file>\n' >&2
}

short_id() {
  printf '%s' "${1:0:8}"
}

agents_field() {
  "$CLAUDE_BIN" agents --json --all 2>/dev/null </dev/null | python3 -I -c '
import json, sys
mode, key, since = sys.argv[1], sys.argv[2], int(sys.argv[3])
try:
    rows = json.load(sys.stdin)
except ValueError:
    sys.exit(3)
for row in rows:
    if mode == "name" and row.get("name") == key and int(row.get("startedAt") or 0) >= since:
        print(row.get("id") or "")
    if mode == "id" and ((row.get("id") or "") == key or (row.get("sessionId") or "").startswith(key)):
        print(row.get("sessionId") or row.get("id") or "")
' "$1" "$2" "${3:-0}"
}

cmd_lock() {
  if [[ "$#" -ne 3 ]]; then
    usage
    return 2
  fi
  local worktree_path="$1"
  local new_title="$2"
  local old_session_id="$3"

  git worktree unlock "$worktree_path" 2>/dev/null || true
  git worktree lock --reason "handoff: owned by $new_title; previous session $old_session_id stopped" "$worktree_path"
}

cmd_start() {
  if [[ "$#" -ne 4 ]]; then
    usage
    return 2
  fi
  local title="$1"
  local model="$2"
  local handoff_file="$3"
  local old_session_id
  old_session_id="$(short_id "$4")"

  if [[ ! -s "$handoff_file" ]]; then
    printf 'handoff file is missing or empty: %s\n' "$handoff_file" >&2
    return 1
  fi
  if [[ -n "$(agents_field name "$title")" ]]; then
    printf 'a session is already titled %s; pick a distinct title\n' "$title" >&2
    return 1
  fi

  local prompt retire_command
  printf -v retire_command 'bash %q retire %q' "$SCRIPT_PATH" "$old_session_id"
  prompt="Read \`$handoff_file\`: it is your prompt. Start your first reply by restating the note's Last session section to the user as written, so they can read what the previous session changed. Confirm the State it lists (branch, HEAD, working tree, worktree lock) matches what you see. The previous session is retired automatically; run \`$retire_command\` to make sure it is gone and check it exits 0 (it is safe to repeat, and the worktree lock keeps the worktree). Pass on any line it or \`$handoff_file.retire.log\` prints about archiving. Then work through the remaining pieces without asking whether to continue, stopping only for a decision that is the user's or an approval your instructions require."

  local since
  since="$(python3 -I -c 'import time; print(int(time.time() * 1000) - 5000)')"
  "$CLAUDE_BIN" --bg --name "$title" --model "$model" --permission-mode "$PERMISSION_MODE" "$prompt" >/dev/null </dev/null

  local waited=0
  local new_id=""
  while [[ "$waited" -lt "$WAIT_SECONDS" ]]; do
    new_id="$(agents_field name "$title" "$since" | head -n 1)" || new_id=""
    if [[ -n "$new_id" ]]; then
      schedule_retire "$old_session_id" "$handoff_file.retire.log"
      printf 'started %s (%s); retiring %s in %ss\n' "$new_id" "$title" "$old_session_id" "$RETIRE_DELAY"
      return 0
    fi
    sleep 1
    waited=$((waited + 1))
  done
  printf 'new session %s did not appear in claude agents within %ss\n' "$title" "$WAIT_SECONDS" >&2
  return 1
}

schedule_retire() {
  # shellcheck disable=SC2016
  python3 -I -c '
import os, subprocess, sys
env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
with open(sys.argv[4], "a") as log:
    subprocess.Popen(
        ["bash", "-c", "sleep \"$1\"; exec bash \"$2\" retire \"$3\"", "retire", *sys.argv[1:4]],
        env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
    )
' "$RETIRE_DELAY" "$SCRIPT_PATH" "$1" "$2"
}

session_pids() {
  local short="$1"
  local full="$2"
  {
    lsof -U 2>/dev/null </dev/null | awk -v sock="rv/$short.sock" 'index($0, sock) { print $2 }'
    if [[ -n "$full" ]]; then
      pgrep -f -- "$full" | grep -vx "$$" || true
    fi
  } | sort -u
}

# `claude rm` keeps a session listed (and resumable) while its recorded worktree is
# locked, and the handoff lock is what keeps that worktree for the new session. When the
# lock is a handoff lock, drop the worktree from the stopped session's job state so `rm`
# removes the session and leaves the worktree alone. Any other lock is respected.
release_handed_off_worktree() {
  local state_file="$1"
  [[ -f "$state_file" ]] || return 0
  local worktree
  worktree="$(python3 -I -c '
import json, sys
try:
    print(json.load(open(sys.argv[1])).get("worktreePath") or "")
except (OSError, ValueError):
    pass
' "$state_file")"
  [[ -n "$worktree" && -d "$worktree" ]] || return 0
  if ! git -C "$worktree" worktree list --porcelain 2>/dev/null </dev/null | python3 -I -c '
import os, sys
path = os.path.realpath(sys.argv[1])
for block in sys.stdin.read().split("\n\n"):
    lines = block.splitlines()
    if lines and os.path.realpath(lines[0].removeprefix("worktree ")) == path:
        sys.exit(0 if any(line.startswith("locked handoff:") for line in lines) else 1)
sys.exit(1)
' "$worktree"; then
    return 0
  fi
  python3 -I -c '
import json, os, sys
path = sys.argv[1]
state = json.load(open(path))
for key in ("worktreePath", "worktreeBranch"):
    state.pop(key, None)
tmp = path + ".tmp"
with open(tmp, "w") as handle:
    json.dump(state, handle)
os.replace(tmp, path)
' "$state_file"
  printf 'kept worktree %s for the session it was handed to\n' "$worktree"
}

cmd_retire() {
  if [[ "$#" -ne 1 ]]; then
    usage
    return 2
  fi
  local short
  short="$(short_id "$1")"
  if [[ -n "${CLAUDE_CODE_SESSION_ID:-}" && "$(short_id "$CLAUDE_CODE_SESSION_ID")" == "$short" ]]; then
    printf 'refusing to retire the session running this command (%s)\n' "$short" >&2
    return 1
  fi

  local full
  full="$(agents_field id "$short" | head -n 1)" || full=""
  [[ "${#1}" -gt 8 && -z "$full" ]] && full="$1"

  local bridge=""
  local name=""
  if [[ -f "$JOBS_DIR/$short/state.json" ]]; then
    read -r bridge name < <(python3 -I -c '
import json, sys
try:
    state = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    state = {}
print(state.get("bridgeSessionId") or "-", state.get("name") or "")
' "$JOBS_DIR/$short/state.json")
    [[ "$bridge" == "-" ]] && bridge=""
  fi

  "$CLAUDE_BIN" stop "$short" >/dev/null 2>&1 </dev/null || true
  release_handed_off_worktree "$JOBS_DIR/$short/state.json"
  "$CLAUDE_BIN" rm "$short" </dev/null || true

  local waited=0
  local pids
  pids="$(session_pids "$short" "$full")"
  while [[ -n "$pids" && "$waited" -lt 5 ]]; do
    sleep 1
    waited=$((waited + 1))
    pids="$(session_pids "$short" "$full")"
  done

  local pid parent
  for pid in $pids; do
    parent="$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
    kill "$pid" 2>/dev/null || true
    if [[ -n "$parent" ]] && ps -o command= -p "$parent" 2>/dev/null | grep -q 'bg-pty-host'; then
      kill "$parent" 2>/dev/null || true
    fi
  done
  [[ -n "$pids" ]] && sleep 1

  local failed=0
  local left
  left="$(session_pids "$short" "$full")"
  if [[ -n "$left" ]]; then
    printf 'still running for %s: pids %s\n' "$short" "$(printf '%s' "$left" | tr '\n' ' ')" >&2
    failed=1
  fi
  local still_listed
  if ! still_listed="$(agents_field id "$short")"; then
    printf 'could not read claude agents to confirm %s was removed\n' "$short" >&2
    failed=1
  elif [[ -n "$still_listed" ]]; then
    printf 'session %s is still listed by claude agents; see the claude rm output above\n' "$short" >&2
    failed=1
  fi
  [[ "$failed" -ne 0 ]] && return 1

  printf 'retired %s\n' "$short"
  if [[ -n "$bridge" ]]; then
    printf 'archive "%s" in the Claude app: it is linked to Remote Control (%s), and a message sent there resumes it\n' "$name" "$bridge"
  fi
}

cmd_copy() {
  if [[ "$#" -ne 1 ]]; then
    usage
    return 2
  fi
  local file_path="$1"

  if command -v pbcopy >/dev/null 2>&1; then
    pbcopy <"$file_path"
  elif command -v wl-copy >/dev/null 2>&1; then
    wl-copy <"$file_path"
  elif command -v xclip >/dev/null 2>&1; then
    xclip -selection clipboard <"$file_path"
  elif command -v clip.exe >/dev/null 2>&1; then
    clip.exe <"$file_path"
  else
    printf 'no supported clipboard command found\n' >&2
    return 1
  fi
}

main() {
  if [[ "$#" -lt 1 ]]; then
    usage
    return 2
  fi
  local subcommand="$1"
  shift
  case "$subcommand" in
    lock) cmd_lock "$@" ;;
    start) cmd_start "$@" ;;
    retire) cmd_retire "$@" ;;
    copy) cmd_copy "$@" ;;
    *)
      usage
      return 2
      ;;
  esac
}

main "$@"
