#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-ticket-state-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/verify-changes.sh"
readonly project="$temporary_root/shop"
readonly stub_bin="$temporary_root/stub-bin"
readonly bare_bin="$temporary_root/bare-bin"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export AGENTS_LINTERS=off
export STUB_PULL_REQUEST="$temporary_root/pull-request.json"
export STUB_TICKET="$temporary_root/ticket.json"
export STUB_CALLS="$temporary_root/calls"

mkdir -p "$XDG_CONFIG_HOME/agents" "$stub_bin" "$bare_bin" "$project/src"
printf '[user]\n\tname = Test\n\temail = test@example.com\n' >"$GIT_CONFIG_GLOBAL"
: >"$STUB_CALLS"
printf 'acme/shop auto\n' >"$XDG_CONFIG_HOME/agents/release"

cat >"$stub_bin/gh" <<'EOF'
#!/usr/bin/env bash
printf 'gh %s\n' "$*" >>"$STUB_CALLS"

if [[ "$1 $2" == "api user" ]]; then
  printf 'me\n'
  exit 0
fi

if [[ "$1 $2" == "pr view" && -s "$STUB_PULL_REQUEST" ]]; then
  cat "$STUB_PULL_REQUEST"
  exit 0
fi

printf 'no pull requests found\n' >&2
exit 1
EOF

cat >"$stub_bin/acli" <<'EOF'
#!/usr/bin/env bash
printf 'acli %s\n' "$*" >>"$STUB_CALLS"

case "$*" in
  "jira auth status") printf '✓ Authenticated\n  Site: example.atlassian.net\n  Email: me@example.com\n' ;;
  "jira workitem view "*)
    if [[ "$(cat "$STUB_TICKET")" == missing ]]; then
      printf '✗ Error: Issue does not exist or you do not have permission to see it.\n' >&2
      exit 1
    fi
    cat "$STUB_TICKET"
    ;;
  *) printf 'unexpected acli call: %s\n' "$*" >&2; exit 2 ;;
esac
EOF
chmod +x "$stub_bin/gh" "$stub_bin/acli"

for tool in git python3 cat dirname sh bash; do
  ln -s "$(command -v "$tool")" "$bare_bin/$tool"
done
ln -s "$stub_bin/gh" "$bare_bin/gh"

git init -q -b main "$project"
git -C "$project" commit -q --allow-empty -m start
printf 'one\n' >"$project/src/app.txt"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

refute() {
  local label="$1" pattern="$2" output="$3"

  if [[ ! "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

readonly merge_commit=3d2b12f6c0ffee0000000000000000000000beef
readonly linked='{pullrequest={dataType=pullrequest, state=OPEN, stateCount=1}}'
readonly unlinked='{}'

pull_request() {
  printf '{"title":"%s","state":"%s","isDraft":%s,"url":"https://github.com/acme/shop/pull/7","author":{"login":"%s"},"mergeCommit":{"oid":"%s"}}\n' \
    "$1" "$2" "$3" "${4:-me}" "$merge_commit" >"$STUB_PULL_REQUEST"
}

ticket() {
  local assignee='null'

  [[ -z "$3" ]] || assignee="{\"emailAddress\":\"$3\",\"displayName\":\"$3\"}"
  printf '{"key":"ABC-12","fields":{"status":{"name":"%s","statusCategory":{"key":"%s"}},"assignee":%s,"customfield_10000":"%s"}}\n' \
    "$1" "$2" "$assignee" "${4:-$linked}" >"$STUB_TICKET"
}

session=1

next_session() {
  session=$((session + 1))
}

edit() {
  printf '{"session_id":"s%s","cwd":"%s","tool_name":"Edit","tool_input":{"file_path":"%s"}}' "$session" "$project" "$project/src/app.txt" \
    | PATH="$stub_bin:$PATH" sh "$hook" edit >/dev/null
}

stop() {
  local message="$1" active="${2:-false}" extra="${3:-}" path="${4:-$stub_bin:$PATH}"

  printf '{"session_id":"s%s","cwd":"%s","stop_hook_active":%s,"last_assistant_message":"%s"%s}' "$session" "$project" "$active" "$message" "$extra" \
    | PATH="$path" sh "$hook" turn
}

git -C "$project" checkout -q -b plain-cleanup
edit
: >"$STUB_PULL_REQUEST"
ticket 'To Do' new ''
quiet="$(stop 'Done.')"
refute 'work without a ticket key says nothing about Jira' 'Jira|ticket' "$quiet"
refute 'work without a ticket key reads no ticket' 'acli' "$(cat "$STUB_CALLS")"

next_session
git -C "$project" checkout -q -b ABC-12-fix-totals
edit
pull_request 'ABC-12: Fix totals' OPEN true
ticket 'To Do' new ''
draft_lag="$(stop 'Done.')"
expect 'a Draft PR with the ticket still To Do blocks' '"decision": "block"' "$draft_lag"
expect 'the block names the ticket, its status and the expected status' 'ABC-12.*To Do.*In Progress' "$draft_lag"
expect 'the block gives the transition command' 'acli jira workitem transition --key ABC-12 --status \\"In Progress\\" --yes' "$draft_lag"
expect 'the block asks to assign the unassigned ticket' 'acli jira workitem assign --key ABC-12 --assignee @me --yes' "$draft_lag"
refute 'the hook never transitions the ticket itself' 'acli jira workitem (transition|assign)' "$(cat "$STUB_CALLS")"
refute 'the same lag is reported once' 'ABC-12' "$(stop 'Done.' true)"

next_session
edit
ticket 'In Progress' indeterminate 'me@example.com'
refute 'a Draft PR with the ticket In Progress and assigned to me is quiet' 'ABC-12' "$(stop 'Done.')"

next_session
edit
ticket 'In Progress' indeterminate 'someone@example.com'
expect 'a ticket assigned to someone else asks to assign it' 'assigned to someone@example.com.*--assignee @me' "$(stop 'Done.')"

next_session
edit
pull_request 'ABC-12: Fix totals' OPEN true teammate
refute 'a teammate'"'"'s Draft PR never asks to take their ticket' 'assignee @me' "$(stop 'Done.')"

next_session
edit
pull_request 'ABC-12: Fix totals' OPEN false
ticket 'In Progress' indeterminate 'me@example.com'
ready_lag="$(stop 'All set.')"
expect 'a Ready PR with the ticket In Progress asks for In Review' 'ABC-12.*In Progress.*In Review' "$ready_lag"
refute 'a Ready PR already linked is not asked to link' 'tix jira link' "$ready_lag"

next_session
edit
ticket 'In Review' indeterminate 'me@example.com' "$unlinked"
unlinked_lag="$(stop 'All set.')"
expect 'a Ready PR in review without a linked PR asks to link it' 'ABC-12.*no PR linked.*tix jira link.*https://github.com/acme/shop/pull/7' "$unlinked_lag"

next_session
edit
ticket 'In Review' indeterminate 'reviewer@example.com'
refute 'a ticket in review with someone else is not reassigned' 'ABC-12' "$(stop 'All set.')"

next_session
edit
pull_request 'ABC-12: Fix totals' MERGED false
ticket 'In Review' indeterminate 'me@example.com'
expect 'a merged PR in a repository that deploys on merge asks for Done' 'ABC-12.*In Review.*Done' "$(stop 'Shipped.')"

next_session
edit
printf 'acme/shop circleci approve=hold\n' >"$XDG_CONFIG_HOME/agents/release"
merged_held="$(stop 'Shipped.')"
expect 'a merged PR awaiting its release asks whether it reached production' 'ABC-12.*production.*Done' "$merged_held"
expect 'a merged PR awaiting its release asks before moving it' 'Has it reached production\? If so' "$merged_held"
refute 'a merged PR awaiting its release does not demand Done outright' 'but it should be Done' "$merged_held"

next_session
edit
transcript="$temporary_root/transcript.jsonl"
printf '{"type":"user","message":{"content":[{"type":"tool_result","content":"Released acme/shop 1111111: deploy-production succeeded."}]}}\n' >"$transcript"
refute 'a release of another commit does not count' 'but it should be Done' "$(stop 'Shipped.' false ",\"transcript_path\":\"$transcript\"")"

next_session
edit
printf '{"type":"user","message":{"content":[{"type":"tool_result","content":"Released acme/shop 3d2b12f: deploy-production succeeded."}]}}\n' >"$transcript"
expect 'a merged PR after its release succeeded asks for Done' 'its production release succeeded.*but it should be Done' "$(stop 'Shipped.' false ",\"transcript_path\":\"$transcript\"")"
printf 'acme/shop auto\n' >"$XDG_CONFIG_HOME/agents/release"

next_session
edit
ticket 'Done' 'done' 'me@example.com'
refute 'a ticket already Done is quiet' 'ABC-12' "$(stop 'Shipped.')"

next_session
edit
pull_request 'ABC-12: Fix totals' OPEN false
no_jira="$(stop 'Done.' false '' "$bare_bin")"
expect 'without acli the block asks the agent to confirm the ticket state' 'ABC-12.*In Review.*could not read' "$no_jira"

next_session
edit
printf 'acli %s\n' "$stub_bin/acli" >"$XDG_CONFIG_HOME/agents/ticket-state"
ticket 'In Progress' indeterminate 'me@example.com'
configured="$(stop 'Done.' false '' "$bare_bin")"
expect 'an acli outside PATH is read from the ticket-state config' 'Jira shows it In Progress' "$configured"
expect 'the instructions name the configured acli by its path' "\`$stub_bin/acli jira workitem transition" "$configured"
rm "$XDG_CONFIG_HOME/agents/ticket-state"

next_session
edit
expect_quiet_subagent="$(stop 'Done.' false ',"agent_id":"helper"')"
refute 'a subagent is not asked about the ticket' 'ABC-12' "$expect_quiet_subagent"

next_session
git -C "$project" checkout -q -b tidy-up
: >"$STUB_PULL_REQUEST"
mkdir -p "$XDG_STATE_HOME/agents/session-name"
printf '{"name":"ABC-12 - Shop - fix totals"}\n' >"$XDG_STATE_HOME/agents/session-name/s$session.json"
edit
ticket 'To Do' new ''
expect 'a ticket key in the session name counts as ticket work' 'ABC-12.*To Do.*In Progress' "$(stop 'Done.')"

next_session
git -C "$project" checkout -q -b support-dates
pull_request 'Support ISO-8601 dates' OPEN true
edit
: >"$STUB_CALLS"
refute 'a ticket-like word inside a PR title is not ticket work' 'ISO-8601' "$(stop 'Done.')"
refute 'a ticket-like word inside a PR title reads no ticket' 'acli' "$(cat "$STUB_CALLS")"

next_session
git -C "$project" checkout -q -b XYZ-9-tidy
edit
printf 'missing\n' >"$STUB_TICKET"
refute 'a key Jira says does not exist is quiet' 'XYZ-9' "$(stop 'Done.')"

next_session
expect_quiet_reply="$(stop 'I looked at the totals code and have a question.')"
refute 'a reply without a completion claim is quiet' 'ABC-12' "$expect_quiet_reply"

if ((failures)); then
  printf '%s ticket-state checks failed\n' "$failures" >&2
  exit 1
fi

printf 'ticket-state checks passed\n'
