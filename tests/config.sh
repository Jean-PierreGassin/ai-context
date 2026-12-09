#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-config-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

# shellcheck disable=SC2034 # consumed by the sourced configuration helper
is_dry_run=false

reject_unsafe_target() {
  return 1
}

record_change() {
  :
}

record_failure() {
  printf '%s\n' "$*" >&2
  exit 1
}

atomic_copy() {
  cp "$1" "$2"
}

match_file_mode() {
  :
}

# shellcheck disable=SC1091 # source path is resolved from the repository root at runtime
source "$repository_root/scripts/lib/config.sh"

desired="$temporary_root/desired.json"
target="$temporary_root/settings.json"
printf '{"outputStyle":"Concise","newSetting":true,"permissions":{"ask":[],"deny":["Read(.env)"]}}\n' >"$desired"

printf '{"outputStyle":"Learning","custom":"keep","permissions":{"ask":["Bash(git push:*)"],"deny":["Read(private.txt)"],"additionalDirectories":["~/notes"]}}\n' >"$target"
merge_json_file "$desired" "$target" '.claude/settings.json'
jq -e '.outputStyle == "Concise" and .custom == "keep" and .newSetting == true' "$target" >/dev/null
jq -e '.permissions == {"ask":["Bash(git push:*)"],"deny":["Read(private.txt)","Read(.env)"],"additionalDirectories":["~/notes"]}' "$target" >/dev/null

rm "$target"
merge_json_file "$desired" "$target" '.claude/settings.json'
jq -e '.outputStyle == "Concise" and .newSetting == true' "$target" >/dev/null

# Entries that run a retired managed hook script are dropped; the user's own hooks and current ones stay.
# shellcheck disable=SC2016 # the fixtures contain literal $HOME text
printf '{"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"sh \\"$HOME/.agents/hooks/verify-changes.sh\\" turn"}]}]}}\n' >"$desired"
# shellcheck disable=SC2016 # the fixture contains literal $HOME text
printf '%s\n' '{"hooks":{
  "PreToolUse":[{"matcher":"Bash","hooks":[
    {"type":"command","command":"sh \"$HOME/.agents/hooks/commit-gate.sh\" check"},
    {"type":"command","command":"sh \"$HOME/.agents/hooks/block-shell-edits.sh\""},
    {"type":"command","command":"~/mine/audit.sh"}]}],
  "PostToolUse":[{"matcher":"Edit","hooks":[
    {"type":"command","command":"sh \"$HOME/.agents/hooks/ask-first.sh\""},
    {"type":"command","command":"sh \"$HOME/.agents/hooks/verify-changes.sh\" edit"}]}],
  "SubagentStart":[{"matcher":"","hooks":[{"type":"command","command":"sh \"$HOME/.agents/hooks/commit-gate.sh\" start"}]}],
  "Stop":[{"matcher":"","hooks":[
    {"type":"command","command":"sh \"$HOME/.agents/hooks/verify-changes.sh\" turn"}]},
    {"matcher":"","hooks":[{"type":"command","command":"bash \"$HOME/.agents/hooks/play-sound.sh\""}]}]}}' >"$target"
merge_json_file "$desired" "$target" '.claude/settings.json'
jq -e '.hooks | has("SubagentStart") | not' "$target" >/dev/null
jq -e '[.hooks.PreToolUse[].hooks[].command] == ["~/mine/audit.sh"]' "$target" >/dev/null
jq -e '[.hooks.PostToolUse[].hooks[].command] == ["sh \"$HOME/.agents/hooks/verify-changes.sh\" edit"]' "$target" >/dev/null
jq -e '[.hooks.Stop[].hooks[].command | select(test("play-sound"))] | length == 0' "$target" >/dev/null
jq -e '[.hooks.Stop[].hooks[].command | select(test("verify-changes"))] | length == 1' "$target" >/dev/null

# shellcheck disable=SC2016 # the fixture contains literal $CLAUDE_PROJECT_DIR text
printf '%s\n' '{"autoCompactEnabled":false,"effortLevel":"medium","env":{"MY_TOOL_HOME":"/opt/mine"},"hooks":{"Stop":[{"matcher":"","hooks":[
  {"type":"command","command":"sh \"$CLAUDE_PROJECT_DIR/.agents/hooks/context-handoff.sh\"","timeout":10}]}]}}' >"$target"
merge_json_file "$repository_root/resources/payload/.claude/settings.json" "$target" '.claude/settings.json'
jq -e '.autoCompactEnabled == true and .autoCompactWindow == 400000' "$target" >/dev/null
jq -e '[.hooks[][].hooks[].command | select(test("context-handoff"))] | length == 0' "$target" >/dev/null
jq -e '.permissions.allow | index("Bash(git push:*)") != null' "$target" >/dev/null
jq -e '.model == "opus" and .effortLevel == "high"' "$target" >/dev/null
jq -e '.disableAgentView == true' "$target" >/dev/null
jq -e '.env.MY_TOOL_HOME == "/opt/mine"' "$target" >/dev/null

owned="$temporary_root/owned-permissions.json"
printf '%s\n' '{"allow":["Bash(git push:*)","Bash(gh pr merge:*)","Bash(dropped:*)"],"ask":["Bash(git push:*)","Bash(gh pr merge:*)","Bash(gh pr comment *)"],"deny":[]}' >"$owned"
printf '%s\n' '{"permissions":{"allow":["Bash(foo:*)","Bash(git push:*)","Bash(gh pr create:*)","Bash(gh pr merge:*)","Bash(dropped:*)"],"ask":["Bash(git push:*)","Bash(mine:*)","Bash(gh pr merge:*)","Bash(gh pr comment *)"],"deny":["Read(secrets/**)"]}}' >"$target"
merge_json_file "$repository_root/resources/payload/.claude/settings.json" "$target" '.claude/settings.json' "$owned"
jq -e '.permissions.allow == ["Bash(foo:*)","Bash(git push:*)","Bash(gh pr create:*)","EnterWorktree"]' "$target" >/dev/null
jq -e '.permissions.ask[0] == "Bash(mine:*)" and (.permissions.ask | index("Bash(gh pr merge:*)") == null)' "$target" >/dev/null
jq -e '.permissions.ask | index("Bash(gh pr comment *)") == null' "$target" >/dev/null
jq -e '[.hooks.PreToolUse[] | select(.matcher == "Bash|Monitor|PowerShell") | .hooks[].command | select(test("merge-gate[.]sh"))] | length == 1' "$target" >/dev/null
jq -e '[.hooks.PreToolUse[] | .matcher as $matcher | .hooks[] | select(.command | test("release-gate[.]sh")) | .matcher = $matcher] | length == 1 and all(.onFailure == "block" and .matcher == "Bash|Monitor|PowerShell")' "$target" >/dev/null
jq -e '[.hooks.PreToolUse[] | select(.matcher == "Bash|Monitor|PowerShell") | .hooks[] | select(.command | test("review-trigger[.]sh"))] | length == 1 and all(.onFailure == "block")' "$target" >/dev/null
jq -e '.permissions.deny == ["Read(secrets/**)","Edit(.env)","Edit(**/.env)"]' "$target" >/dev/null
jq -e '[.autoMode.allow[] | select(test("gh pr merge"))] | length > 0 and all(test("the user asked for"))' "$target" >/dev/null

jq '.hooks.PreToolUse |= map(if .matcher == "Bash|Monitor|PowerShell" then .hooks |= map(select(.command | test("release-gate[.]sh"))) elif .matcher == "Bash" then .hooks += [{"type": "command", "command": "sh \"$CLAUDE_PROJECT_DIR/.agents/hooks/merge-gate.sh\""}, {"type": "command", "command": "sh \"$CLAUDE_PROJECT_DIR/.agents/hooks/review-trigger.sh\""}] else . end)' \
  "$repository_root/resources/payload/.claude/settings.json" >"$target"
merge_json_file "$repository_root/resources/payload/.claude/settings.json" "$target" '.claude/settings.json'
jq -e '[.hooks.PreToolUse[] | .matcher as $matcher | .hooks[] | select(.command | test("(merge-gate|review-trigger)[.]sh")) | $matcher] == ["Bash|Monitor|PowerShell", "Bash|Monitor|PowerShell"]' "$target" >/dev/null

printf '%s\n' '{"permissions":{"allow":["Bash(foo:*)","Bash(gh pr merge:*)"]}}' >"$target"
merge_json_file "$repository_root/resources/payload/.claude/settings.json" "$target" '.claude/settings.json'
jq -e '.permissions.allow | index("Bash(foo:*)") != null and index("Bash(gh pr merge:*)") != null' "$target" >/dev/null

owned_permissions() {
  python3 "$repository_root/scripts/state.py" owned-permissions --scope project --target "$temporary_root" \
    --payload "$repository_root/resources/payload" --state-root "$temporary_root/state" \
    --legacy-permissions "$repository_root/resources/previous-owned-permissions.txt"
}

jq -e '.allow == [] and .ask == [] and .deny == []' <<<"$(owned_permissions)" >/dev/null

history_root="$temporary_root/state/project/$(printf '%s' "$(cd "$temporary_root" && pwd -P)" | shasum -a 256 | cut -c1-16)"
mkdir -p "$history_root"
jq -nc --arg target "$(cd "$temporary_root" && pwd -P)" '{schema_version: 1, scope: "project", target: $target, owned_skill_paths: []}' >"$history_root/ownership.json"
legacy_owned="$(owned_permissions)"
jq -e '.allow | index("Bash(gh pr merge:*)") != null' <<<"$legacy_owned" >/dev/null
jq -e '.ask | index("Bash(git push:*)") != null and index("Bash(gh pr merge:*)") != null' <<<"$legacy_owned" >/dev/null

printf '{"env":{"CLAUDE_CODE_EXPERIMENTAL_CODE_MODE":"1","MY_TOOL_HOME":"/opt/mine"}}\n' >"$target"
merge_json_file "$repository_root/resources/payload/.claude/settings.json" "$target" '.claude/settings.json'
jq -e '(.env | has("CLAUDE_CODE_EXPERIMENTAL_CODE_MODE") | not) and .env.MY_TOOL_HOME == "/opt/mine"' "$target" >/dev/null
printf '{"env":{"CLAUDE_CODE_EXPERIMENTAL_CODE_MODE":"0"}}\n' >"$target"
merge_json_file "$repository_root/resources/payload/.claude/settings.json" "$target" '.claude/settings.json'
jq -e '.env.CLAUDE_CODE_EXPERIMENTAL_CODE_MODE == "0"' "$target" >/dev/null
printf '{"env":{"CLAUDE_CODE_EXPERIMENTAL_CODE_MODE":"1"}}\n' >"$target"
merge_json_file "$desired" "$target" '.claude/settings.json'
jq -e 'has("env") | not' "$target" >/dev/null
