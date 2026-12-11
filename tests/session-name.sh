#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-session-name-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hooks_copy="$temporary_root/hooks with space"
readonly hook="$hooks_copy/session-name.sh"
readonly stub_bin="$temporary_root/stub-bin"
readonly bare_bin="$temporary_root/bare-bin"
readonly rex_calls="$temporary_root/rex-calls"
readonly transcripts="$temporary_root/transcripts"
export HOME="$temporary_root/home"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"
export CLAUDE_CONFIG_DIR="$temporary_root/claude"
export CLAUDE_CODE_ENTRYPOINT=cli
export CLAUDE_PID="$$"
export REX_STUB_CALLS="$rex_calls"
export REX_STUB_FAIL=
export REX_STUB_WHOAMI=live
export REX_STUB_LABEL=calm-reef
export REX_STUB_SESSION=session:s1
readonly rex_data="$temporary_root/rex data"
export REX_SERVER="unix://${rex_data// /%20}/server.sock"
export REX_STUB_WINDOWS=1
unset REX_BLOCK CLAUDE_CODE_SESSION_ID
readonly repositories="$temporary_root/repositories"
readonly outside="$temporary_root/outside"
hook_path="$bare_bin"
event_cwd="$outside"

mkdir -p "$hooks_copy" "$stub_bin" "$bare_bin" "$CLAUDE_CONFIG_DIR" "$transcripts" "$HOME" "$XDG_CONFIG_HOME/agents" "$outside"
cp -R "$repository_root/resources/payload/.agents/hooks/." "$hooks_copy/"
for tool in sh python3 dirname git; do
  ln -s "$(command -v "$tool")" "$bare_bin/$tool"
done
: >"$rex_calls"

cat >"$stub_bin/rex" <<'EOF'
#!/bin/sh
if [ "$1" = whoami ]; then
  if [ "$REX_STUB_WHOAMI" = live ]; then
    printf '{"session_id":"%s","window_id":"window:w1","block_id":"%s"}\n' "$REX_STUB_SESSION" "$REX_BLOCK"
  else
    printf '{"session_id":null,"window_id":null,"block_id":null}\n'
  fi
  exit 0
fi
if [ "$1 $2" = "session list" ]; then
  printf '%s\n' "${REX_STUB_SESSIONS:-{\"sessions\":[]\}}"
  exit 0
fi
if [ "$1 $2" = "session inspect" ]; then
  inspected="$3"
  moved_out=0
  while read -r call; do
    case "$call" in
      "window move"*)
        [ "$REX_STUB_AFTER_MOVE" = fail ] && exit 1
        [ "$REX_STUB_AFTER_MOVE" = other ] && inspected=session:other
        ;;
    esac
    case "$call" in
      "window move -s $3 "*) moved_out=$((moved_out + 1)) ;;
    esac
  done <"$REX_STUB_CALLS"
  printf '{"session_id":"%s","label":"%s","windows":[' "$inspected" "$REX_STUB_LABEL"
  if [ "$3" = "$REX_STUB_SESSION" ]; then
    prefix=w first=$((moved_out + 1)) last=$((REX_STUB_WINDOWS + 1))
  else
    prefix=h first=$((moved_out + 1)) last="${REX_STUB_HOME_WINDOWS:-1}"
  fi
  index="$first"
  while [ "$index" -le "$last" ]; do
    [ "$index" -gt "$first" ] && printf ','
    printf '{"window_id":"window:%s%s"}' "$prefix" "$index"
    index=$((index + 1))
  done
  printf ']}\n'
  exit 0
fi
printf '%s\n' "$*" >>"$REX_STUB_CALLS"
[ "$1" != "$REX_STUB_FAIL" ] || exit 1
[ "$1" != new ] || printf '{"session_id":"session:created"}\n'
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

transcript() {
  printf '%s/%s.jsonl' "$transcripts" "$1"
}

hook_event() {
  local session="$1" event_name="$2" source="${3:-startup}"
  [[ -f "$(transcript "$session")" ]] || : >"$(transcript "$session")"
  jq -nc --arg session "$session" --arg transcript "$(transcript "$session")" --arg event "$event_name" --arg source "$source" \
    --arg cwd "$event_cwd" --arg prompt "${event_prompt:-hello}" \
    '{session_id: $session, transcript_path: $transcript, hook_event_name: $event, source: $source, cwd: $cwd, prompt: $prompt}'
}

prompt() {
  hook_event "$1" UserPromptSubmit | PATH="$hook_path" sh "$hook" prompt
}

start() {
  hook_event "$1" SessionStart "${2:-startup}" | PATH="$hook_path" sh "$hook" start
}

name() {
  local session="$1" label="$2" status=0 output

  output="$(cd "$outside" && CLAUDE_CODE_SESSION_ID="${caller_session-$session}" PATH="$hook_path" sh "$hook" set "$session" "$label" 2>&1)" \
    || status=$?
  printf '%s\n%s' "$status" "$output"
}

record_title() {
  jq -nc --arg session "$1" --arg title "$2" '{type: "custom-title", customTitle: $title, sessionId: $session}' >>"$(transcript "$1")"
}

for valid in \
  'ABC-140 - Report export - adjusting the gate' \
  'Tooling - Refactor - hardening foundations' \
  'ABC-140 - Search - re-indexing' \
  'Checkout - Bug fix - fixing the read/write split' \
  'Order book - Feature - adding row labels' \
  'Guides - Docs - explaining the setup' \
  'Search - Spike - ranking'; do
  expect "accepts '$valid'" $'^0\n' "$(name "valid-$RANDOM" "$valid")"
done

for invalid in \
  'fix-login-redirect' \
  'Single' \
  'Billing - fixing rounding' \
  'ABC-7 - Checkout' \
  'One - Two - Three - Four' \
  'ABC-140 - event-resolution - adjusting the gate' \
  'Checkout - bug-fix - fixing rounding' \
  'tooling - Refactor - hardening foundations' \
  'ABC-140 - report export - adjusting the gate' \
  '2026 - Review - planning the year' \
  'ABC-140 -  - adjusting the gate' \
  'workspace/app - Bug fix - fixing rounding' \
  'Billing - Bugfix - fixing rounding' \
  'Billing - bug fix - fixing rounding' \
  'Order book - Row labels - adding row labels' \
  'ABC-140 - Report export - adjusting the gate ' \
  $'ABC-140 - Report export - adjusting\nthe gate'; do
  expect "rejects '$invalid'" $'^1\n' "$(name "invalid-$RANDOM" "$invalid")"
done

expect 'a kind outside the list is refused with the list' $'^1\n.*kind must be one of Bug fix, Feature, Refactor, Chore, Docs, Review, Investigation or Spike' \
  "$(name kind-check 'Billing - Bugfix - fixing rounding')"
expect 'an empty session id is refused' $'^2\n.*session id' "$(name '' 'Tooling - Refactor - hardening foundations')"

ask="$(prompt asked)"
expect 'the first prompt asks for a name in the format with an example' \
  '"hookEventName": "UserPromptSubmit".*"additionalContext".*<TICKET-KEY> - <Area> - <what it does>.*ABC-140 - Report export - adjusting the gate' "$ask"
expect 'the ask asks again on later prompts' '"additionalContext"' "$(prompt asked)"
expect 'the ask comes a third time' '"additionalContext"' "$(prompt asked)"
expect 'the ask stops after three prompts' '^$' "$(prompt asked)"
expect 'compaction brings the ask back' '"hookEventName": "SessionStart".*"additionalContext".*<TICKET-KEY>' "$(start asked compact)"
expect 'a plain start does not ask' '^$' "$(start fresh-start)"

# shellcheck disable=SC2016 # the backticks delimit Markdown code in the ask, not command substitution
command="$(jq -r '.hookSpecificOutput.additionalContext' <<<"$ask" | sed -n 's/.*`\(sh .* set .*\)`.*/\1/p')"
apostrophe_name="Billing - Bug fix - fixing O'Brien's invoice"
quoted_name="$(python3 -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$apostrophe_name")"
example_name="'ABC-140 - Report export - adjusting the gate'"
expect 'the suggested command quotes the path with a space and the session id' "^sh '[^']*hooks with space/session-name[.]sh' set asked " "$command"
expect 'the suggested command runs with an apostrophe in the name' 'Named the session' \
  "$(PATH="$hook_path" sh -c "${command/"$example_name"/"$quoted_name"}" 2>&1)"
expect 'the name with an apostrophe becomes the title' "\"sessionTitle\": \"Billing - Bug fix - fixing O'Brien's invoice\"" "$(prompt asked)"

expect 'a session is named only once' $'^1\n.*already named' "$(name asked 'Tooling - Refactor - another name')"

prompt other-caller >/dev/null
expect 'a session cannot name another session' $'^1\n.*not this session' \
  "$(caller_session=the-caller name other-caller 'Billing - Bug fix - invoice rounding')"
expect 'a session another one tried to name is still unnamed' '"additionalContext"' "$(prompt other-caller)"
expect 'naming from outside an agent shell still works' $'^0\n' "$(caller_session='' name no-caller 'Billing - Bug fix - invoice rounding')"

expect 'an invalid name is rejected and asked again' $'^1\n.*Try once more.*<TICKET-KEY> - <Area> - <what it does>' \
  "$(name rejected 'fix-checkout-rounding')"
expect 'a second invalid name stops asking' $'^1\n.*unnamed' "$(name rejected 'fix-rounding')"
expect 'a rejected session is not asked again' '^$' "$(prompt rejected)"

prompt titled >/dev/null
expect 'naming without Rex sets only the title' $'^0\n[^\n]*title changes at the next prompt[.]$' \
  "$(name titled 'ABC-140 - Report export - adjusting the gate')"
expect 'the next prompt sets the Claude Code title' \
  '"hookEventName": "UserPromptSubmit", "sessionTitle": "ABC-140 - Report export - adjusting the gate"' "$(prompt titled)"
record_title titled 'ABC-140 - Report export - adjusting the gate'
expect 'a confirmed title is not set again' '^$' "$(prompt titled)"

prompt unconfirmed >/dev/null
name unconfirmed 'Tooling - Refactor - hardening foundations' >/dev/null
expect 'the title is set at the next prompt' '"sessionTitle"' "$(prompt unconfirmed)"
expect 'an unconfirmed title is retried once' '"sessionTitle"' "$(prompt unconfirmed)"
unconfirmed_notice="$(prompt unconfirmed)"
expect 'an unconfirmed title is not retried twice' '^[^"]*[{]"systemMessage": ' "$unconfirmed_notice"
expect 'an unconfirmed title is reported once, with the command to set it' \
  'did not change to [^T]*Tooling - Refactor - hardening foundations.*/rename Tooling - Refactor - hardening foundations' "$unconfirmed_notice"
expect 'an unconfirmed title is not reported again' '^$' "$(prompt unconfirmed)"

printf '{"type":"user","message":{"content":"what is a \\"custom-title\\" record?"}}\n' >"$(transcript mentions)"
expect 'a transcript that only mentions custom-title is still asked' '"additionalContext"' "$(prompt mentions)"

record_title user-renamed 'Search - Spike - ranking'
expect 'a session the user renamed is not asked' '^$' "$(prompt user-renamed)"
expect 'a session the user renamed is not renamed' $'^1\n.*user' "$(name user-renamed 'Search - Spike - other words')"

named_job='0011aabb-0000-4000-8000-000000000003'
mkdir -p "$CLAUDE_CONFIG_DIR/jobs/0011aabb"
jq -n --arg session "$named_job" '{sessionId: $session, name: "ABC-9 - Search - tuning", nameSource: "user"}' \
  >"$CLAUDE_CONFIG_DIR/jobs/0011aabb/state.json"
expect 'a job the user named is not asked' '^$' "$(prompt "$named_job")"
expect 'a job the user named is not renamed' $'^1\n.*user' "$(name "$named_job" 'ABC-9 - Search - other words')"

running_job='abcdef12-0000-4000-8000-000000000001'
stopped_job='abcdef34-0000-4000-8000-000000000002'
for job in "$running_job:working" "$stopped_job:stopped"; do
  mkdir -p "$CLAUDE_CONFIG_DIR/jobs/${job:0:8}"
  jq -n --arg session "${job%%:*}" --arg state "${job##*:}" '{sessionId: $session, state: $state, name: "auto words", nameSource: "auto"}' \
    >"$CLAUDE_CONFIG_DIR/jobs/${job:0:8}/state.json"
  job_hash_before="$(cksum <"$CLAUDE_CONFIG_DIR/jobs/${job:0:8}/state.json")"
  prompt "${job%%:*}" >/dev/null
  name "${job%%:*}" 'Billing - Bug fix - fixing rounding' >/dev/null
  for _ in 1 2 3 4; do prompt "${job%%:*}" >/dev/null; done
  expect "the hook never writes the state file of a ${job##*:} job" "^$job_hash_before\$" \
    "$(cksum <"$CLAUDE_CONFIG_DIR/jobs/${job:0:8}/state.json")"
done

for headless in sdk-cli sdk-ts mcp; do
  expect "a $headless run is never asked" '^$' "$(CLAUDE_CODE_ENTRYPOINT=$headless prompt "headless-$headless")"
  expect "a $headless run cannot be named" $'^1\n.*[Hh]eadless' \
    "$(CLAUDE_CODE_ENTRYPOINT=$headless name "headless-$headless" 'Billing - Bug fix - fixing rounding')"
done

rex_name() {
  REX_BLOCK="$1" hook_path="$stub_bin:$bare_bin" name "$2" "$3"
}

rex_start() {
  REX_BLOCK="$1" hook_path="$stub_bin:$bare_bin" start "$2" >/dev/null
}

new_repository() {
  git init -q "$1"
  git -C "$1" -c user.name=test -c user.email=test@example.com commit -q --allow-empty -m init
}

new_repository "$repositories/order-book"
git -C "$repositories/order-book" worktree add -q "$repositories/worktrees/fix-rounding" -b fix-rounding
new_repository "$repositories/storefront-app"
new_repository "$repositories/ShopKit"
readonly areas_file="$XDG_CONFIG_HOME/agents/session-name"

mkdir -p "$rex_data/servers/this/snapshot" "$rex_data/servers/other/snapshot"
jq -n --arg endpoint "$REX_SERVER" '{endpoint: $endpoint}' >"$rex_data/servers/this/runtime.json"
jq -n '{endpoint: "unix:///elsewhere/server.sock"}' >"$rex_data/servers/other/runtime.json"
cat >"$temporary_root/save-label.py" <<'EOF'
import sqlite3, sys

database, session, label, is_default = sys.argv[1:]
connection = sqlite3.connect(database)
connection.execute(
    "create table if not exists sessions (id text primary key, position integer not null default 0, label text,"
    " label_is_default integer, revision integer, active_window_id text, layout text not null default '{}')"
)
connection.execute("insert or replace into sessions (id, label, label_is_default) values (?, ?, ?)", (session, label, int(is_default)))
connection.commit()
EOF

saved_label() {
  python3 "$temporary_root/save-label.py" "$rex_data/servers/${4:-this}/snapshot/snapshot.db" "$1" "$2" "$3"
}

: >"$rex_calls"
expect 'without REX_BLOCK, rex is never called' '^$' "$(
  hook_path="$stub_bin:$bare_bin" name no-block 'Billing - Bug fix - fixing rounding' >/dev/null
  cat "$rex_calls"
)"
expect 'with REX_BLOCK but no rex on PATH, naming sets only the title' $'^0\n[^\n]*title changes at the next prompt[.]$' \
  "$(REX_BLOCK=block:test name no-rex 'Billing - Bug fix - fixing rounding')"

event_cwd="$repositories/worktrees/fix-rounding"
saved_label session:fresh calm-reef 1
REX_STUB_SESSION=session:fresh rex_start block:fresh fresh
: >"$rex_calls"
expect 'an agent in a session with the label Rex created names its tab and labels the session with its area' \
  $'^0\n.*Renamed the Rex tab and labelled the session "Order-Book"' \
  "$(REX_STUB_SESSION=session:fresh rex_name block:fresh fresh 'Tooling - Refactor - hardening foundations')"
expect 'the tab gets the kind and description, the session the area of the main checkout' \
  $'^window rename window:w1 Refactor - hardening foundations\nsession rename session:fresh Order-Book$' "$(cat "$rex_calls")"
expect 'the ask lists every kind' 'Kind is the type of work, one of Bug fix, Feature, Refactor, Chore, Docs, Review, Investigation or Spike, written exactly so' "$(prompt kind-ask)"
expect 'the ask tells a chore from a feature and an investigation from a spike' 'Chore changes settings, limits, data or tooling without new behaviour.*Investigation finds out what happened' "$(prompt kind-ask)"
expect 'the ask names the area of the repository' '"additionalContext".*area for this folder is .Order-Book.[.]' "$(prompt area-ask)"

event_cwd="$repositories/order-book"
REX_STUB_SESSION=session:two REX_STUB_WINDOWS=2 rex_start block:first-tab first-tab
REX_STUB_SESSION=session:two REX_STUB_WINDOWS=2 rex_start block:second-tab second-tab
saved_label session:two calm-reef 1
REX_STUB_SESSION=session:two REX_STUB_WINDOWS=2 rex_name block:first-tab first-tab 'Order book - Bug fix - fixing the order book' >/dev/null
saved_label session:two Order-Book 0
: >"$rex_calls"
expect 'a second agent tab in a session already labelled with the area names only its tab' $'^0\n.*Renamed the Rex tab; the session label stays' \
  "$(REX_STUB_SESSION=session:two REX_STUB_WINDOWS=2 REX_STUB_LABEL=Order-Book rex_name block:second-tab second-tab 'Order book - Feature - adding row labels')"
expect 'the second tab carries its own task' $'^window rename window:w1 Feature - adding row labels$' "$(cat "$rex_calls")"

saved_label session:many calm-reef 1
REX_STUB_SESSION=session:many REX_STUB_WINDOWS=3 rex_start block:many many
: >"$rex_calls"
REX_STUB_SESSION=session:many REX_STUB_WINDOWS=3 rex_name block:many many 'Order book - Bug fix - fixing totals' >/dev/null
expect 'a session with several tabs and the label Rex created still gets the area' $'\nsession rename session:many Order-Book$' "$(cat "$rex_calls")"

saved_label session:spare calm-reef 1
area_sessions='{"sessions":[{"session_id":"session:spare","label":"calm-reef"},{"session_id":"session:home","label":"Order-Book"}]}'
REX_STUB_SESSION=session:spare rex_start block:spare spare
: >"$rex_calls"
expect 'a new lone session whose area already has a session takes in its tabs instead of moving away' \
  $'^0\n.*brought the "Order-Book" session.s tabs into this one, now labelled "Order-Book"' \
  "$(REX_STUB_SESSION=session:spare REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$area_sessions" rex_name block:spare spare 'Order book - Review - checking the totals change')"
expect 'the area tabs move in, the emptied area session ends and this session takes the area label' \
  $'^window rename window:w1 Review - checking the totals change\nwindow move -s session:home window:h1 --to session:spare --before window:w1\nsession kill session:home\nsession rename session:spare Order-Book$' \
  "$(cat "$rex_calls")"

for after_move in fail other; do
  saved_label "session:unsure-$after_move" calm-reef 1
  REX_STUB_SESSION="session:unsure-$after_move" REX_STUB_WINDOWS=0 rex_start block:unsure "unsure-$after_move"
  : >"$rex_calls"
  unsure_output="$(REX_STUB_SESSION="session:unsure-$after_move" REX_STUB_WINDOWS=0 REX_STUB_AFTER_MOVE="$after_move" REX_STUB_SESSIONS="$area_sessions" \
    rex_name block:unsure "unsure-$after_move" 'Order book - Chore - raising the limit')"
  expect "a session whose inspect after the move gives '$after_move' is moved from" '^window move ' "$(grep '^window move' "$rex_calls")"
  expect "a session whose inspect after the move gives '$after_move' is never ended" '^0$' "$(grep -c 'session kill' "$rex_calls" || true)"
  expect "a session whose inspect after the move gives '$after_move' is reported as left open" 'left the "Order-Book" session open' "$unsure_output"
done

saved_label session:busy calm-reef 1
REX_STUB_SESSION=session:busy rex_start block:busy busy
: >"$rex_calls"
busy_output="$(REX_STUB_SESSION=session:busy REX_STUB_WINDOWS=1 REX_STUB_SESSIONS="$area_sessions" rex_name block:busy busy 'Order book - Investigation - checking the export')"
expect 'a session that still has tabs after the move is left running' $'^window rename window:w1 Investigation - checking the export\nwindow move -s session:busy window:w1 --to session:home --focus$' "$(cat "$rex_calls")"
expect 'a session left running is reported as left open' 'left the old session open' "$busy_output"

saved_label session:refused calm-reef 1
REX_STUB_SESSION=session:refused rex_start block:refused refused
: >"$rex_calls"
REX_STUB_SESSION=session:refused REX_STUB_SESSIONS="$area_sessions" REX_STUB_FAIL=window rex_name block:refused refused 'Order book - Chore - raising the limit' >/dev/null
expect 'when Rex refuses the move the session is labelled with the area' $'\nsession rename session:refused Order-Book$' "$(cat "$rex_calls")"

saved_label session:refused-alone calm-reef 1
REX_STUB_SESSION=session:refused-alone REX_STUB_WINDOWS=0 rex_start block:refused-alone refused-alone
: >"$rex_calls"
refused_alone_output="$(REX_STUB_SESSION=session:refused-alone REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$area_sessions" REX_STUB_FAIL=window \
  rex_name block:refused-alone refused-alone 'Order book - Chore - raising the limit')"
expect 'when Rex refuses to bring the area tabs to a lone tab its session is labelled with the area' \
  $'\nwindow move -s session:home window:h1 --to session:refused-alone --before window:w1\nsession rename session:refused-alone Order-Book$' "$(cat "$rex_calls")"
if [[ "$refused_alone_output" == *brought* ]]; then
  printf 'FAIL a refused gather claims tabs were brought in: %s\n' "$refused_alone_output" >&2
  failures=$((failures + 1))
fi

for kept in 'Website' 'Demo · Website' 'website work' 'rex-orchestra-design' 'launch-test' 'calm-reef'; do
  saved_label "session:kept-$kept" "$kept" 0
  REX_STUB_SESSION="session:kept-$kept" REX_STUB_LABEL="$kept" rex_start block:kept "kept-$kept"
  : >"$rex_calls"
  REX_STUB_SESSION="session:kept-$kept" REX_STUB_LABEL="$kept" rex_name block:kept "kept-$kept" 'Order book - Bug fix - fixing checkout' >/dev/null
  expect "a session the user labelled '$kept' keeps its label" $'^window rename window:w1 Bug fix - fixing checkout$' "$(cat "$rex_calls")"
done

saved_label session:renamed calm-reef 1
REX_STUB_SESSION=session:renamed REX_STUB_LABEL=my-work rex_start block:renamed renamed
expect 'a session relabelled since Rex last saved it keeps its label' $'^0\n.*Renamed the Rex tab; the session label stays' \
  "$(REX_STUB_SESSION=session:renamed REX_STUB_LABEL=my-work rex_name block:renamed renamed 'Order book - Bug fix - fixing checkout')"

REX_STUB_SESSION=session:unsaved rex_start block:unsaved unsaved
expect 'a session Rex has not saved yet keeps its label' $'^0\n.*the session label stays' \
  "$(REX_STUB_SESSION=session:unsaved rex_name block:unsaved unsaved 'Order book - Bug fix - fixing checkout')"

saved_label session:elsewhere calm-reef 1 other
REX_STUB_SESSION=session:elsewhere rex_start block:elsewhere elsewhere
expect "another server's saved label is not read" $'^0\n.*the session label stays' \
  "$(REX_STUB_SESSION=session:elsewhere rex_name block:elsewhere elsewhere 'Order book - Bug fix - fixing checkout')"

mkdir -p "$rex_data/servers/stale/snapshot"
cp "$rex_data/servers/this/runtime.json" "$rex_data/servers/stale/runtime.json"
saved_label session:ambiguous calm-reef 1
saved_label session:ambiguous calm-reef 1 stale
REX_STUB_SESSION=session:ambiguous rex_start block:ambiguous ambiguous
expect 'two saved servers with the same address keep the label' $'^0\n.*the session label stays' \
  "$(REX_STUB_SESSION=session:ambiguous rex_name block:ambiguous ambiguous 'Order book - Bug fix - fixing checkout')"
rm -r "$rex_data/servers/stale"

saved_label session:remote calm-reef 1
REX_STUB_SESSION=session:remote rex_start block:remote remote
expect 'a server that is not a local socket keeps its label' $'^0\n.*the session label stays' \
  "$(REX_SERVER=tcp://example.com:7000 REX_STUB_SESSION=session:remote rex_name block:remote remote 'Order book - Bug fix - fixing checkout')"

printf 'Storefront: %s/storefront-*\nWebsite\n# notes: %s/*\n' "$repositories" "$repositories" >"$areas_file"
event_cwd="$repositories/storefront-app"
saved_label session:listed calm-reef 1
REX_STUB_SESSION=session:listed rex_start block:listed listed
: >"$rex_calls"
REX_STUB_SESSION=session:listed rex_name block:listed listed 'Storefront - Bug fix - fixing the basket' >/dev/null
expect 'a repository matching a glob in the area list gets that area' $'\nsession rename session:listed Storefront$' "$(cat "$rex_calls")"
expect 'the ask names the listed area' 'area for this folder is .Storefront.[.]' "$(prompt listed-ask)"

event_cwd="$repositories/ShopKit"
saved_label session:unlisted calm-reef 1
REX_STUB_SESSION=session:unlisted rex_start block:unlisted unlisted
: >"$rex_calls"
REX_STUB_SESSION=session:unlisted rex_name block:unlisted unlisted 'Shop - Bug fix - fixing the basket' >/dev/null
expect 'a repository no glob matches falls back to its folder name, keeping its capitals' $'\nsession rename session:unlisted ShopKit$' \
  "$(cat "$rex_calls")"

rm "$areas_file"

event_cwd="$outside"
REX_STUB_SESSION=session:outside rex_start block:outside outside
: >"$rex_calls"
REX_STUB_SESSION=session:outside rex_name block:outside outside 'Notes - Spike - sketching ideas' >/dev/null
expect 'outside a repository only the tab is named' $'^window rename window:w1 Spike - sketching ideas$' "$(cat "$rex_calls")"
outside_ask="$(prompt outside-ask)"
expect 'outside a repository the ask names no area' '^asked without an area$' \
  "$([[ "$outside_ask" == *additionalContext* && "$outside_ask" != *'area for this folder'* ]] && echo 'asked without an area')"

edit_event() {
  jq -nc --arg session "$1" --arg file "$2" --arg cwd "$event_cwd" '{session_id: $session, hook_event_name: "PostToolUse", cwd: $cwd, tool_name: "Edit", tool_input: {file_path: $file}}' \
    | REX_BLOCK="$3" PATH="$stub_bin:$bare_bin" sh "$hook" edit
}

cwd_change() {
  jq -nc --arg session "$1" --arg old "$event_cwd" --arg new "$2" '{session_id: $session, hook_event_name: "CwdChanged", cwd: $new, old_cwd: $old, new_cwd: $new}' \
    | REX_BLOCK="$3" PATH="$stub_bin:$bare_bin" sh "$hook" cwd
}

REX_STUB_SESSION=session:task rex_start block:task task
: >"$rex_calls"
REX_STUB_SESSION=session:task REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$area_sessions" cwd_change task "$repositories/order-book" block:task
expect 'a lone agent started outside any area keeps its tab and takes in the session of the area it enters' \
  $'^window move -s session:home window:h1 --to session:task --before window:w1\nsession kill session:home\nsession rename session:task Order-Book$' "$(cat "$rex_calls")"
expect 'the ask then names the area it entered' 'area for this folder is .Order-Book.[.]' "$(prompt task)"

: >"$rex_calls"
REX_STUB_SESSION=session:home REX_STUB_SESSIONS="$area_sessions" cwd_change task "$repositories/storefront-app" block:task
expect 'a placed tab stays where it is when the agent moves to another repository' '^$' "$(cat "$rex_calls")"

REX_STUB_SESSION=session:lone rex_start block:lone lone
: >"$rex_calls"
REX_STUB_SESSION=session:lone cwd_change lone "$temporary_root" block:lone
expect 'a folder outside any repository moves nothing' '^$' "$(cat "$rex_calls")"
REX_STUB_SESSION=session:lone REX_STUB_WINDOWS=0 cwd_change lone "$repositories/worktrees/fix-rounding" block:lone
expect 'without a session for the area, a lone tab labels its own session, using the area of the main checkout' \
  $'^session rename session:lone Order-Book$' "$(cat "$rex_calls")"

REX_STUB_SESSION=session:busy-task rex_start block:busy-task busy-task
: >"$rex_calls"
REX_STUB_SESSION=session:busy-task REX_STUB_SESSIONS="$area_sessions" cwd_change busy-task "$repositories/order-book" block:busy-task
expect 'a session that still has tabs after the move is left running' $'^window move -s session:busy-task window:w1 --to session:home --focus$' "$(cat "$rex_calls")"

event_cwd="$repositories/order-book"
REX_STUB_SESSION=session:inside rex_start block:inside inside
: >"$rex_calls"
REX_STUB_SESSION=session:inside cwd_change inside "$repositories/storefront-app" block:inside
expect 'an agent started in an area keeps its tab where it is' '^$' "$(cat "$rex_calls")"
event_cwd="$outside"

: >"$rex_calls"
REX_STUB_SESSION=session:x REX_STUB_SESSIONS="$area_sessions" cwd_change stranger "$repositories/order-book" block:unclaimed
expect 'a session that did not start in the terminal moves no tab' '^$' "$(cat "$rex_calls")"

CLAUDE_PID="$PPID" REX_STUB_SESSION=session:home rex_start block:task intruder
: >"$rex_calls"
REX_STUB_SESSION=session:home REX_STUB_SESSIONS="$area_sessions" cwd_change intruder "$repositories/storefront-app" block:task
expect 'a session started outside an area in a terminal another live session owns moves no tab' '^$' "$(cat "$rex_calls")"

event_cwd="$repositories/order-book"
REX_STUB_SESSION=session:inrepo rex_start block:inrepo inrepo
event_cwd="$outside"
REX_BLOCK=block:inrepo hook_path="$stub_bin:$bare_bin" start inrepo compact >/dev/null
: >"$rex_calls"
REX_STUB_SESSION=session:inrepo cwd_change inrepo "$repositories/storefront-app" block:inrepo
expect 'a session started in an area still keeps its tab after compacting outside a repository' '^$' "$(cat "$rex_calls")"

REX_BLOCK=block:task hook_path="$stub_bin:$bare_bin" start task compact >/dev/null
: >"$rex_calls"
REX_STUB_SESSION=session:home cwd_change task "$repositories/storefront-app" block:task
expect 'a placed tab stays where it is after compacting outside a repository' '^$' "$(cat "$rex_calls")"

REX_STUB_SESSION=session:resumed rex_start block:resumed resumed
event_cwd="$repositories/order-book"
REX_BLOCK=block:resumed hook_path="$stub_bin:$bare_bin" start resumed resume >/dev/null
event_cwd="$outside"
: >"$rex_calls"
REX_STUB_SESSION=session:resumed cwd_change resumed "$repositories/storefront-app" block:resumed
expect 'a session resumed in an area keeps its tab where it is' '^$' "$(cat "$rex_calls")"
expect 'placing a tab shares the lock agent-tab takes to find or create area sessions, and keeps no other state' 'lock' \
  "$(ls "$XDG_STATE_HOME/agents/agent-tab")"
expect 'placing a tab keeps no state of its own about area sessions' '^$' "$(find "$XDG_STATE_HOME/agents/session-name" -maxdepth 1 -name '*area-sessions*')"

REX_STUB_SESSION=session:retry rex_start block:retry retry
: >"$rex_calls"
REX_STUB_SESSION=session:retry REX_STUB_SESSIONS="$area_sessions" REX_STUB_FAIL=window cwd_change retry "$repositories/order-book" block:retry
REX_STUB_SESSION=session:retry REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$area_sessions" cwd_change retry "$repositories/order-book" block:retry
expect 'a move Rex refused is tried again at the next directory change' \
  $'^window move -s session:retry window:w1 --to session:home --focus\nwindow move -s session:retry window:w1 --to session:home --focus\nsession kill session:retry$' \
  "$(cat "$rex_calls")"

event_cwd="$repositories/order-book"
CLAUDE_PID="$PPID" REX_STUB_SESSION=session:fresh rex_start block:fresh child
: >"$rex_calls"
expect 'another session in a terminal a live session owns leaves Rex alone' $'^0\n.*another session' \
  "$(rex_name block:fresh child 'Billing - Bug fix - fixing rounding')"
expect 'another session in an owned terminal renames nothing' '^$' "$(cat "$rex_calls")"

CLAUDE_CODE_ENTRYPOINT=sdk-cli rex_start block:headless headless-owner
: >"$rex_calls"
CLAUDE_CODE_ENTRYPOINT=cli REX_BLOCK=block:headless hook_path="$stub_bin:$bare_bin" name headless-owner 'Billing - Bug fix - fixing rounding' >/dev/null
expect 'a headless start never claims the terminal' '^$' "$(cat "$rex_calls")"

expect 'a session that did not start in the terminal leaves Rex alone' $'^0\n.*another session' \
  "$(rex_name block:unclaimed stranger 'Billing - Bug fix - fixing rounding')"

sleep 0 &
dead_pid=$!
wait "$dead_pid"
CLAUDE_PID="$dead_pid" REX_STUB_SESSION=session:reused rex_start block:reused first-owner
REX_STUB_SESSION=session:reused rex_start block:reused second-owner
saved_label session:reused calm-reef 1
: >"$rex_calls"
REX_STUB_SESSION=session:reused rex_name block:reused second-owner 'ABC-140 - Report export - adjusting the gate' >/dev/null
expect 'a later session takes over a terminal whose owner exited, and a ticket key replaces the kind in the tab' \
  $'^window rename window:w1 ABC-140 - adjusting the gate\n' "$(cat "$rex_calls")"

rex_start block:gone stale
expect 'a block Rex no longer knows is left alone' $'^0\n.*Rex could not find' \
  "$(REX_STUB_WHOAMI=stale rex_name block:gone stale 'Billing - Bug fix - fixing rounding')"

python3 -c 'import time; time.sleep(60)' --model haiku -n Orchestrator /orchestrate &
launched_pid=$!
: >"$rex_calls"
CLAUDE_PID="$launched_pid" rex_start block:launched launched
expect 'a session named at launch labels its Rex tab with that name' '^window rename window:w1 Orchestrator$' "$(cat "$rex_calls")"
expect 'a session named at launch is never asked to name itself' '^$' "$(CLAUDE_PID="$launched_pid" prompt launched)"
kill "$launched_pid"
wait "$launched_pid" 2>/dev/null || true
python3 -c 'import time; time.sleep(60)' --name=Night\ shift &
launched_pid=$!
: >"$rex_calls"
CLAUDE_PID="$launched_pid" rex_start block:spaced spaced
expect 'a launch name with spaces is kept whole' '^window rename window:w1 Night shift$' "$(cat "$rex_calls")"
kill "$launched_pid"
wait "$launched_pid" 2>/dev/null || true
python3 -c 'import time; time.sleep(60)' --name Orchestrator &
launched_pid=$!
expect 'a session named at launch with a separate --name refuses another name' $'^1\n.*already named this session' \
  "$(CLAUDE_PID="$launched_pid" name separate 'Billing - Bug fix - fixing rounding')"
kill "$launched_pid"
wait "$launched_pid" 2>/dev/null || true
python3 -c 'import time; time.sleep(60)' -n '' /orchestrate &
launched_pid=$!
: >"$rex_calls"
CLAUDE_PID="$launched_pid" rex_start block:empty empty
expect 'an empty launch name labels nothing' '^$' "$(cat "$rex_calls")"
expect 'an empty launch name still asks for a name' '"additionalContext"' "$(CLAUDE_PID="$launched_pid" prompt empty)"
kill "$launched_pid"
wait "$launched_pid" 2>/dev/null || true

saved_label session:partial calm-reef 1
REX_STUB_SESSION=session:partial rex_start block:partial partial
expect 'a refused tab label is reported on its own' $'^0\n.*Labelled the Rex session "Order-Book", but Rex refused the tab label' \
  "$(REX_STUB_SESSION=session:partial REX_STUB_FAIL=window rex_name block:partial partial 'Billing - Bug fix - fixing rounding')"
saved_label session:partial-session calm-reef 1
REX_STUB_SESSION=session:partial-session rex_start block:partial-session partial-session
expect 'a refused session label is reported on its own' $'^0\n.*Renamed the Rex tab, but Rex refused the session label' \
  "$(REX_STUB_SESSION=session:partial-session REX_STUB_FAIL=session rex_name block:partial-session partial-session 'Billing - Bug fix - fixing rounding')"

event_cwd="$outside"
lowercase_sessions='{"sessions":[{"session_id":"session:lowercase-home","label":"order-book"}]}'
REX_STUB_SESSION=session:lowercase rex_start block:lowercase lowercase
: >"$rex_calls"
REX_STUB_SESSION=session:lowercase REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$lowercase_sessions" cwd_change lowercase "$repositories/order-book" block:lowercase
expect 'a session labelled with the area in another case is the area session' \
  $'^window move -s session:lowercase-home window:h1 --to session:lowercase --before window:w1\nsession kill session:lowercase-home\nsession rename session:lowercase Order-Book$' \
  "$(cat "$rex_calls")"

REX_STUB_SESSION=session:in-lowercase rex_start block:in-lowercase in-lowercase
: >"$rex_calls"
REX_STUB_SESSION=session:in-lowercase REX_STUB_LABEL=order-book cwd_change in-lowercase "$repositories/order-book" block:in-lowercase
expect 'a tab already in a session labelled with the area in another case stays' '^$' "$(cat "$rex_calls")"

printf 'Storefront: %s/storefront-*\n' "$repositories" >"$areas_file"
storefront_sessions='{"sessions":[{"session_id":"session:storefront-home","label":"Storefront"}]}'
# shellcheck disable=SC2016 # the backticks delimit Markdown code in the ask, not command substitution
expect 'outside a repository the ask offers the listed areas' 'pick the area of the repository the work will change, whatever channel, product or service the request names: `Storefront`' \
  "$(prompt listed-outside-ask)"

REX_STUB_SESSION=session:named rex_start block:named named
: >"$rex_calls"
named_output="$(REX_STUB_SESSION=session:named REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$storefront_sessions" \
  rex_name block:named named 'StoreFront - Investigation - checking the basket')"
expect 'outside a repository a name whose area is listed, in any case, joins the lone tab with that area session' \
  $'^0\n.*brought the "Storefront" session.s tabs into this one, now labelled "Storefront"[.]$' "$named_output"
expect 'the tab is renamed and stays, the area tabs move in and the emptied area session ends' \
  $'^window rename window:w1 Investigation - checking the basket\nwindow move -s session:storefront-home window:h1 --to session:named --before window:w1\nsession kill session:storefront-home\nsession rename session:named Storefront$' \
  "$(cat "$rex_calls")"
: >"$rex_calls"
REX_STUB_SESSION=session:named REX_STUB_LABEL=Storefront REX_STUB_SESSIONS="$area_sessions" edit_event named "$repositories/order-book/app/basket.php" block:named
expect 'a tab placed by its name moves to the area of the first repository the agent edits' \
  $'^window move -s session:named window:w1 --to session:home --focus$' "$(cat "$rex_calls")"
expect 'its name then carries that area, set as the title at the next prompt' '"sessionTitle": "Order-Book - Investigation - checking the basket"' "$(prompt named)"
: >"$rex_calls"
REX_STUB_SESSION=session:home REX_STUB_SESSIONS="$storefront_sessions" edit_event named "$repositories/storefront-app/basket.php" block:named
REX_STUB_SESSION=session:home REX_STUB_SESSIONS="$storefront_sessions" cwd_change named "$repositories/storefront-app" block:named
expect 'a tab placed by the repository it edits stays there' '^$' "$(cat "$rex_calls")"

mkdir -p "$outside/notes"
printf 'Storefront: %s/storefront-*\nNotes: %s/notes\n' "$repositories" "$outside" >"$areas_file"
REX_STUB_SESSION=session:ticketed rex_start block:ticketed ticketed
REX_STUB_SESSION=session:ticketed REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$storefront_sessions" rex_name block:ticketed ticketed 'ABC-9 - Storefront - fixing the basket' >/dev/null
: >"$rex_calls"
REX_STUB_SESSION=session:ticketed REX_STUB_LABEL=Storefront REX_STUB_SESSIONS="$area_sessions" edit_event ticketed "$outside/notes/memory.md" block:ticketed
expect 'an edit outside any repository places nothing, even in a listed folder' '^$' "$(cat "$rex_calls")"
jq -nc --arg session ticketed --arg file "$repositories/order-book/basket.ipynb" --arg cwd "$event_cwd" '{session_id: $session, hook_event_name: "PostToolUse", cwd: $cwd, tool_name: "NotebookEdit", tool_input: {notebook_path: $file}}' \
  | REX_BLOCK=block:ticketed REX_STUB_SESSION=session:ticketed REX_STUB_LABEL=Storefront REX_STUB_SESSIONS="$area_sessions" PATH="$stub_bin:$bare_bin" sh "$hook" edit
expect 'a notebook edit in a repository places the tab' $'^window move -s session:ticketed window:w1 --to session:home --focus$' "$(cat "$rex_calls")"
expect 'a ticket name keeps its key and takes the new area' '"sessionTitle": "ABC-9 - Order-Book - fixing the basket"' "$(prompt ticketed)"
REX_BLOCK=block:ticketed hook_path="$stub_bin:$bare_bin" start ticketed resume >/dev/null
: >"$rex_calls"
REX_STUB_SESSION=session:home REX_STUB_SESSIONS="$storefront_sessions" edit_event ticketed "$repositories/storefront-app/basket.php" block:ticketed
expect 'a session resumed outside any area is placed again by the repository it edits' \
  $'^window move -s session:home window:w1 --to session:storefront-home --focus$' "$(cat "$rex_calls")"
printf 'Storefront: %s/storefront-*\n' "$repositories" >"$areas_file"

REX_STUB_SESSION=session:ticket-name rex_start block:ticket-name ticket-name
: >"$rex_calls"
ticket_output="$(REX_STUB_SESSION=session:ticket-name REX_STUB_WINDOWS=2 rex_name block:ticket-name ticket-name 'ABC-7 - Storefront - fixing the basket')"
expect 'a ticket name whose area is listed, with no session for it, gets a new area session' \
  $'^window rename window:w1 ABC-7 - fixing the basket\nnew Storefront --shell=none --json -- /usr/bin/true\nwindow move -s session:ticket-name window:w1 --to session:created --focus$' \
  "$(cat "$rex_calls")"
expect 'a move that leaves tabs behind says the old session stayed open' \
  $'^0\n.*moved it into the "Storefront" session and left the old session open[.]$' "$ticket_output"

REX_STUB_SESSION=session:in-storefront rex_start block:in-storefront in-storefront
: >"$rex_calls"
in_storefront_output="$(REX_STUB_SESSION=session:in-storefront REX_STUB_LABEL=storefront \
  rex_name block:in-storefront in-storefront 'Storefront - Chore - tidying the basket')"
expect 'a tab already in the area session named by its name only gets its label' \
  $'^window rename window:w1 Chore - tidying the basket$' "$(cat "$rex_calls")"
expect 'a tab already in the area session is reported as staying there' \
  $'^0\n.*Renamed the Rex tab; it is already in the "Storefront" session[.]$' "$in_storefront_output"

REX_STUB_SESSION=session:unlisted-name rex_start block:unlisted-name unlisted-name
: >"$rex_calls"
REX_STUB_SESSION=session:unlisted-name REX_STUB_SESSIONS="$storefront_sessions" \
  rex_name block:unlisted-name unlisted-name 'Rex - Investigation - checking the hook' >/dev/null
expect 'outside a repository a name whose area is not listed names only the tab' \
  $'^window rename window:w1 Investigation - checking the hook$' "$(cat "$rex_calls")"

REX_STUB_SESSION=session:task-tab rex_start block:task-tab task-tab
: >"$rex_calls"
task_tab_output="$(REX_STUB_SESSION=session:task-tab REX_STUB_WINDOWS=0 REX_STUB_HOME_WINDOWS=2 REX_STUB_SESSIONS="$storefront_sessions" \
  rex_name block:task-tab task-tab 'Storefront - Bug fix - fixing the basket')"
expect 'a lone task tab stays in its own session, which takes in the area session tabs and then its label' \
  $'^window rename window:w1 Bug fix - fixing the basket\nwindow move -s session:storefront-home window:h1 --to session:task-tab --before window:w1\nwindow move -s session:storefront-home window:h2 --to session:task-tab --before window:w1\nsession kill session:storefront-home\nsession rename session:task-tab Storefront$' \
  "$(cat "$rex_calls")"
expect 'a lone task tab is reported as staying put' \
  $'^0\n.*Renamed the Rex tab and brought the "Storefront" session.s tabs into this one, now labelled "Storefront"[.]$' "$task_tab_output"

REX_STUB_SESSION=session:first-task rex_start block:first-task first-task
: >"$rex_calls"
first_task_output="$(REX_STUB_SESSION=session:first-task REX_STUB_WINDOWS=0 rex_name block:first-task first-task 'Storefront - Feature - adding a basket note')"
expect 'a lone task tab with no area session yet labels its own session instead of moving' \
  $'^window rename window:w1 Feature - adding a basket note\nsession rename session:first-task Storefront$' "$(cat "$rex_calls")"
expect 'a lone task tab that only labelled its session says so' $'^0\n.*Renamed the Rex tab and labelled its session "Storefront"[.]$' "$first_task_output"

REX_STUB_SESSION=session:stuck-task rex_start block:stuck-task stuck-task
: >"$rex_calls"
stuck_output="$(REX_STUB_SESSION=session:stuck-task REX_STUB_WINDOWS=0 REX_STUB_AFTER_MOVE=other REX_STUB_SESSIONS="$storefront_sessions" \
  rex_name block:stuck-task stuck-task 'Storefront - Chore - tidying the basket')"
expect 'an area session that cannot be confirmed empty is never ended or relabelled away' '^0$' "$(grep -c 'session kill\|session rename' "$rex_calls" || true)"
expect 'an area session left running is reported as left open' 'left the "Storefront" session open' "$stuck_output"
rm "$areas_file"

mkdir -p "$outside/tools/hooks"
printf 'Storefront: %s/storefront-* # the shop front, not %s/order-*\nTooling: %s/tools\n' "$repositories" "$repositories" "$outside" >"$areas_file"
# shellcheck disable=SC2016 # the backticks delimit Markdown code in the ask, not command substitution
expect 'outside a repository the ask describes each listed area that has a description' \
  'pick the area of the repository the work will change, whatever channel, product or service the request names: `Storefront` [(]the shop front, not [^)]*/order-[*][)], `Tooling`[.]' "$(prompt described-outside-ask)"
event_cwd="$repositories/storefront-app"
expect 'a repository matching a glob before the description gets that area' 'area for this folder is .Storefront.[.]' "$(prompt described-repository-ask)"
event_cwd="$repositories/order-book"
expect 'a path in a description is not read as a glob' 'area for this folder is .Order-Book.[.]' "$(prompt description-path-ask)"
event_cwd="$outside/tools/hooks"
expect 'a folder outside any repository, inside a listed folder, gets that area' 'area for this folder is .Tooling.[.]' "$(prompt listed-folder-ask)"
saved_label session:tools calm-reef 1
REX_STUB_SESSION=session:tools rex_start block:tools tools
: >"$rex_calls"
REX_STUB_SESSION=session:tools rex_name block:tools tools 'Tooling - Chore - tidying the hooks' >/dev/null
expect 'a session started in a listed folder outside any repository is labelled with its area' \
  $'^window rename window:w1 Chore - tidying the hooks\nsession rename session:tools Tooling$' "$(cat "$rex_calls")"
event_cwd="$outside"
expect 'a folder outside any repository that no glob lists still gets no area' \
  'pick the area of the repository the work will change' "$(prompt unlisted-folder-ask)"
tooling_sessions='{"sessions":[{"session_id":"session:tooling-home","label":"Tooling"}]}'
REX_STUB_SESSION=session:wanderer rex_start block:wanderer wanderer
: >"$rex_calls"
REX_STUB_SESSION=session:wanderer REX_STUB_WINDOWS=0 REX_STUB_SESSIONS="$tooling_sessions" cwd_change wanderer "$outside/tools/hooks" block:wanderer
expect 'a lone agent that enters a listed folder outside any repository keeps its tab and takes in that area session' \
  $'^window move -s session:tooling-home window:h1 --to session:wanderer --before window:w1\nsession kill session:tooling-home\nsession rename session:wanderer Tooling$' "$(cat "$rex_calls")"
rm "$areas_file"

rex_prompt() {
  REX_BLOCK="$1" hook_path="$stub_bin:$bare_bin" event_prompt="$3" prompt "$2"
}

python3 -c 'import time; time.sleep(60)' -n Orchestrator /orchestrate &
launched_pid=$!
saved_label session:launched-orchestrator calm-reef 1
: >"$rex_calls"
CLAUDE_PID="$launched_pid" REX_STUB_SESSION=session:launched-orchestrator rex_start block:launched-orchestrator launched-orchestrator
expect 'an orchestrator named at launch labels its tab and its session' \
  $'^window rename window:w1 Orchestrator\nsession rename session:launched-orchestrator Orchestrator$' "$(cat "$rex_calls")"
: >"$rex_calls"
CLAUDE_PID="$launched_pid" REX_STUB_SESSION=session:launched-orchestrator REX_STUB_WINDOWS=0 \
  cwd_change launched-orchestrator "$repositories/order-book" block:launched-orchestrator
expect 'an orchestrator named at launch is not placed by a folder it enters' '^$' "$(cat "$rex_calls")"
kill "$launched_pid"
wait "$launched_pid" 2>/dev/null || true

python3 -c 'import time; time.sleep(60)' -n 'Night shift' &
launched_pid=$!
saved_label session:night calm-reef 1
: >"$rex_calls"
CLAUDE_PID="$launched_pid" REX_STUB_SESSION=session:night rex_start block:night night
expect 'any other launch name labels only the tab' '^window rename window:w1 Night shift$' "$(cat "$rex_calls")"
kill "$launched_pid"
wait "$launched_pid" 2>/dev/null || true

saved_label session:typed calm-reef 1
REX_STUB_SESSION=session:typed rex_start block:typed typed
: >"$rex_calls"
typed_output="$(REX_STUB_SESSION=session:typed rex_prompt block:typed typed /orchestrate)"
expect 'typing /orchestrate labels the tab and its session' \
  $'^window rename window:w1 Orchestrator\nsession rename session:typed Orchestrator$' "$(cat "$rex_calls")"
expect 'typing /orchestrate sets the session title instead of asking for a name' '"sessionTitle": "Orchestrator"[}][}]$' "$typed_output"
record_title typed Orchestrator
expect 'an orchestrator is never asked for a name later' '^$' "$(prompt typed)"
expect 'an orchestrator refuses another name' $'^1\n.*already named "Orchestrator"' "$(name typed 'Tooling - Chore - coordinating sessions')"
: >"$rex_calls"
REX_STUB_SESSION=session:typed REX_STUB_LABEL=Orchestrator REX_STUB_WINDOWS=0 edit_event typed "$repositories/order-book/notes.md" block:typed
expect 'an orchestrator is not placed by a file it edits' '^$' "$(cat "$rex_calls")"

saved_label session:kept-label Website 0
REX_STUB_SESSION=session:kept-label REX_STUB_LABEL=Website rex_start block:kept-label kept-label
: >"$rex_calls"
REX_STUB_SESSION=session:kept-label REX_STUB_LABEL=Website rex_prompt block:kept-label kept-label '/orchestrate check on Billing' >/dev/null
expect 'an orchestrator keeps a session label the user chose' '^window rename window:w1 Orchestrator$' "$(cat "$rex_calls")"

prompt converted >/dev/null
name converted 'Billing - Bug fix - invoice rounding' >/dev/null
prompt converted >/dev/null
record_title converted 'Billing - Bug fix - invoice rounding'
expect 'a session the hook named earlier takes the orchestrator title' '"sessionTitle": "Orchestrator"' "$(event_prompt=/orchestrate prompt converted)"

record_title user-orchestrator 'My own title'
expect 'an orchestrator keeps a title the user chose' '^$' "$(event_prompt=/orchestrate prompt user-orchestrator)"

record_title cleared 'Billing - Bug fix - invoice rounding'
mkdir -p "$CLAUDE_CONFIG_DIR/sessions"
printf '{"sessionId":"cleared","name":"Billing - Bug fix - invoice rounding","nameSource":"hook"}' >"$CLAUDE_CONFIG_DIR/sessions/$CLAUDE_PID.json"
expect 'a hook title carried over /clear gives way to the orchestrator title' '"sessionTitle": "Orchestrator"' "$(event_prompt=/orchestrate prompt cleared)"
record_title cleared-by-user 'My own title'
printf '{"sessionId":"cleared-by-user","name":"My own title","nameSource":"user"}' >"$CLAUDE_CONFIG_DIR/sessions/$CLAUDE_PID.json"
expect 'a title the user chose is kept over /clear' '^$' "$(event_prompt=/orchestrate prompt cleared-by-user)"
rm "$CLAUDE_CONFIG_DIR/sessions/$CLAUDE_PID.json"

expect 'another command that starts the same way still asks for a name' '"additionalContext"' "$(event_prompt=/orchestrated prompt other-command)"

if ((failures > 0)); then
  exit 1
fi

printf 'session-name tests passed\n'
