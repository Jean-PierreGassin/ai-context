#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-session-name-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/session-name.sh"
readonly stub_bin="$temporary_root/stub-bin"
readonly rex_calls="$temporary_root/rex-calls"
readonly transcript="$temporary_root/transcript.jsonl"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"
export CLAUDE_CONFIG_DIR="$temporary_root/claude"
export REX_STUB_CALLS="$rex_calls"
export REX_STUB_STATUS=0
unset REX_BLOCK

mkdir -p "$stub_bin" "$CLAUDE_CONFIG_DIR"
: >"$rex_calls"
: >"$transcript"

cat >"$stub_bin/rex" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$REX_STUB_CALLS"
exit "$REX_STUB_STATUS"
EOF
chmod +x "$stub_bin/rex"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

prompt() {
  jq -nc --arg session "$1" --arg transcript "$transcript" \
    '{session_id: $session, transcript_path: $transcript, hook_event_name: "UserPromptSubmit", prompt: "Fix the checkout rounding bug"}' \
    | sh "$hook" prompt
}

name() {
  local session="$1" label="$2" status=0 output

  output="$(sh "$hook" set "$session" "$label" 2>&1)" || status=$?
  printf '%s\n%s' "$status" "$output"
}

for valid in \
  'ABC-140 - Event resolution - adjusting the gate' \
  'Tooling - Agent setup - hardening foundations' \
  'Billing - fixing rounding' \
  'ABC-7 - Checkout'; do
  expect "accepts '$valid'" $'^0\n' "$(name "valid-$RANDOM" "$valid")"
done

for invalid in \
  'fix-login-redirect' \
  'Single' \
  'One - Two - Three - Four' \
  'ABC-140 - event-resolution - adjusting the gate' \
  'tooling - Agent setup - hardening foundations' \
  'ABC-140 - event resolution - adjusting the gate' \
  'ABC-140 -  - adjusting the gate' \
  'workspace/app - Bugfix - fixing rounding' \
  'ABC-140 - Event resolution - adjusting the gate ' \
  $'ABC-140 - Event resolution - adjusting\nthe gate'; do
  expect "rejects '$invalid'" $'^1\n' "$(name "invalid-$RANDOM" "$invalid")"
done

expect 'the first prompt asks for a name in the format with an example and the command' \
  '"hookEventName": "UserPromptSubmit".*"additionalContext".*<TICKET-KEY> - <Area> - <what it does>.*ABC-140 - Event resolution - adjusting the gate.*session-name[.]sh.* set .*asked-session' \
  "$(prompt asked-session)"
expect 'the ask comes once' '^$' "$(prompt asked-session)"

expect 'an invalid name is rejected and asked again' $'^1\n.*Try once more.*<TICKET-KEY> - <Area> - <what it does>' \
  "$(name asked-session 'fix-checkout-rounding')"
expect 'a second invalid name stops asking' $'^1\n.*unnamed' "$(name asked-session 'fix-rounding')"
expect 'a rejected session has no title to set' '^$' "$(prompt asked-session)"

expect 'naming without Rex sets only the title' '^0.*title' "$(name titled 'ABC-140 - Event resolution - adjusting the gate')"
expect 'the next prompt sets the Claude Code title' \
  '"hookEventName": "UserPromptSubmit", "sessionTitle": "ABC-140 - Event resolution - adjusting the gate"' "$(prompt titled)"
expect 'the title is set once' '^$' "$(prompt titled)"
expect 'without REX_BLOCK, rex is never called' '^$' "$(
  PATH="$stub_bin:$PATH" name no-block 'Billing - fixing rounding' >/dev/null
  cat "$rex_calls"
)"
expect 'with REX_BLOCK but no rex on PATH, naming still succeeds' '^0' "$(REX_BLOCK=block:test name no-rex 'Billing - fixing rounding')"

: >"$rex_calls"
expect 'naming inside Rex succeeds' '^0.*Rex' \
  "$(REX_BLOCK=block:test PATH="$stub_bin:$PATH" name in-rex 'Tooling - Agent setup - hardening foundations')"
expect 'inside Rex, the session and tab are renamed' \
  $'^session rename Tooling - Agent setup - hardening foundations\nwindow rename Tooling - hardening foundations$' "$(cat "$rex_calls")"

: >"$rex_calls"
REX_BLOCK=block:test PATH="$stub_bin:$PATH" name ticket-tab 'ABC-140 - Event resolution - adjusting the gate' >/dev/null
expect 'a ticket name drops the key from the tab' 'window rename Event resolution - adjusting the gate$' "$(cat "$rex_calls")"

: >"$rex_calls"
REX_BLOCK=block:test PATH="$stub_bin:$PATH" name ticket-area-tab 'ABC-7 - Checkout' >/dev/null
expect 'a ticket and area name is the area in the tab' 'window rename Checkout$' "$(cat "$rex_calls")"

: >"$rex_calls"
REX_BLOCK=block:test PATH="$stub_bin:$PATH" name short-tab 'Billing - fixing rounding' >/dev/null
expect 'a two-part name is the tab label as it is' 'window rename Billing - fixing rounding$' "$(cat "$rex_calls")"

expect 'a failing rex does not fail naming' '^0' \
  "$(REX_STUB_STATUS=1 REX_BLOCK=block:test PATH="$stub_bin:$PATH" name rex-fails 'Billing - fixing rounding')"

job_session='abcdef12-0000-4000-8000-000000000001'
mkdir -p "$CLAUDE_CONFIG_DIR/jobs/abcdef12"
jq -n --arg session "$job_session" '{sessionId: $session, state: "working", name: "fix-rounding", nameSource: "auto"}' \
  >"$CLAUDE_CONFIG_DIR/jobs/abcdef12/state.json"
name "$job_session" 'Billing - fixing rounding' >/dev/null
expect 'a background job is renamed in its state file' '"Billing - fixing rounding" "user" "working"' \
  "$(jq -r '[.name, .nameSource, .state] | map(@json) | join(" ")' "$CLAUDE_CONFIG_DIR/jobs/abcdef12/state.json")"
name 'abcdef12-0000-4000-8000-000000000002' 'Billing - fixing rounding' >/dev/null
expect 'a job file for another session is left alone' '"Billing - fixing rounding"' \
  "$(jq -c '.name' "$CLAUDE_CONFIG_DIR/jobs/abcdef12/state.json")"
expect 'no job file is created for a session without one' '^1$' \
  "$(find "$CLAUDE_CONFIG_DIR/jobs" -name state.json | wc -l | tr -d ' ')"

named_job='0011aabb-0000-4000-8000-000000000003'
mkdir -p "$CLAUDE_CONFIG_DIR/jobs/0011aabb"
jq -n --arg session "$named_job" '{sessionId: $session, name: "ABC-9 - Search - tuning", nameSource: "user"}' \
  >"$CLAUDE_CONFIG_DIR/jobs/0011aabb/state.json"
expect 'a session the user already named is not asked' '^$' "$(prompt "$named_job")"

printf '{"type":"custom-title","customTitle":"Search - Spike - ranking","sessionId":"titled-before"}\n' >"$transcript"
expect 'a session that already has a custom title is not asked' '^$' "$(prompt titled-before)"

if ((failures > 0)); then
  exit 1
fi

printf 'session-name tests passed\n'
