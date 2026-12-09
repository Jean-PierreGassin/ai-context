#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-explain-tool-errors-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/explain-tool-errors.sh"
readonly python_stub="$temporary_root/python-stub"
readonly stat_error="stat: cannot read file system information for '%Sm': No such file or directory"
readonly stat_hint="This \`stat\` is GNU stat, where -f reports the file system: use \`stat -c\` with GNU formats, such as \`stat -c %y FILE\` for the modification time or \`stat -c %s FILE\` for the size."
readonly cp_hint="This \`cp\` is GNU cp, which has no -c: use \`cp --reflink=auto\` to clone where the file system allows it, or plain \`cp\`."
export XDG_STATE_HOME="$temporary_root/state"

mkdir -p "$python_stub"
cat >"$python_stub/python3" <<'EOF'
#!/bin/sh
echo python-started
EOF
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

claude_failure() {
  local session="$1" error="$2" agent="${3:-}"

  jq -n --arg session "$session" --arg error "$error" --arg agent "$agent" \
    '{session_id: $session, agent_id: $agent, hook_event_name: "PostToolUseFailure", tool_name: "Bash", tool_input: {command: "x"}, error: ("Exit code 1\n" + $error)}' \
    | sh "$hook"
}

codex_result() {
  local session="$1" response="$2"

  jq -n --arg session "$session" --argjson response "$response" \
    '{session_id: $session, hook_event_name: "PostToolUse", tool_name: "Bash", tool_input: {command: "x"}, tool_response: $response}' \
    | sh "$hook"
}

context() {
  jq -r '.hookSpecificOutput | "\(.hookEventName): \(.additionalContext)"'
}

expect 'GNU stat given BSD -f is explained' "PostToolUseFailure: $stat_hint" "$(claude_failure one "$stat_error" | context)"
expect 'the same signature is explained once per session' '' "$(claude_failure one "$stat_error")"
expect 'another session is explained again' "PostToolUseFailure: $stat_hint" "$(claude_failure two "$stat_error" | context)"
expect 'a subagent is explained on its own' "PostToolUseFailure: $stat_hint" "$(claude_failure two "$stat_error" helper | context)"
expect 'GNU stat given an attached BSD format is explained' "PostToolUseFailure: $stat_hint" \
  "$(claude_failure three "/usr/local/bin/stat: invalid option -- '%'" | context)"
expect 'GNU cp given BSD -c is explained' "PostToolUseFailure: $cp_hint" \
  "$(claude_failure three "cp: invalid option -- 'c'" | context)"
expect 'a Codex result object is explained' "PostToolUse: $stat_hint" \
  "$(codex_result four "$(jq -n --arg error "$stat_error" '{stdout: "", stderr: $error, exit_code: 1}')" | context)"
expect 'a Codex result string is explained' "PostToolUse: $cp_hint" \
  "$(codex_result four '"cp: invalid option -- '\''c'\''"' | context)"
expect 'a missing file is not explained' '' "$(claude_failure five "stat: cannot statx 'f.txt': No such file or directory")"
expect 'an unrelated failure is not explained' '' "$(claude_failure five 'ls: f.txt: No such file or directory')"
expect 'an unrelated failure never starts Python' '' \
  "$(PATH="$python_stub:$PATH" claude_failure six 'ls: f.txt: No such file or directory')"

if ((failures > 0)); then
  exit 1
fi

printf 'explain-tool-errors tests passed\n'
