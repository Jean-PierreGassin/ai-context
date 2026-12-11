#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
payload_root="$repository_root/resources/payload"
readonly payload_root
fixture_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-test.XXXXXX")"
readonly fixture_root
trap 'rm -rf "$fixture_root"' EXIT

readonly state_home="$fixture_root/state"
readonly state_root="$state_home/ai-context"
readonly project_root="$fixture_root/project"
readonly fresh_root="$fixture_root/fresh"
readonly global_root="$fixture_root/home"
readonly invalid_root="$fixture_root/invalid"
readonly inline_root="$fixture_root/inline"
readonly symlink_root="$fixture_root/symlink-home"
readonly outside_root="$fixture_root/outside"
readonly version_target="$fixture_root/version-target"
readonly ownership_root="$fixture_root/ownership-target"
readonly release_root="$fixture_root/release"
readonly upgrade_root="$fixture_root/upgrade"
readonly upgrade_home="$fixture_root/upgrade-home"
readonly rex_root="$fixture_root/rex-home"
readonly bytecode_home="$fixture_root/bytecode-home"

scope=project
caller_dir=
force_install=false
replace_config=false
previous_home="$HOME"

# ---------- Harness ----------

fail() {
  printf '%s\n' "$*" >&2
  exit 1
}

run_install() {
  "$repository_root/scripts/install.sh" "$scope" "$caller_dir" "$force_install" false false "$replace_config"
}

run_dry_install() {
  "$repository_root/scripts/install.sh" "$scope" "$caller_dir" "$force_install" true false "$replace_config"
}

run_release_install() {
  "$release_root/scripts/install.sh" "$scope" "$caller_dir" false false false false >/dev/null
}

run_rollback() {
  "$repository_root/scripts/rollback.sh" "$scope" "$caller_dir" "${1:-}" false </dev/null
}

assert_jq() {
  local expression="$1"
  local path="$2"
  jq -e "$expression" "$path" >/dev/null
}

assert_toml() {
  local expression="$1"
  local path="$2"
  python3 -c "import pathlib, tomllib; data=tomllib.loads(pathlib.Path('$path').read_text()); assert $expression"
}

file_mode() {
  python3 -c 'import os, stat, sys; print(oct(stat.S_IMODE(os.stat(sys.argv[1]).st_mode)))' "$1"
}

file_inode() {
  python3 -c 'import os, sys; print(os.stat(sys.argv[1]).st_ino)' "$1"
}

file_hash() {
  shasum -a 256 "$1" | awk '{print $1}'
}

snapshot_history() {
  local target="$1" payload="$2"
  python3 "$repository_root/scripts/state.py" history \
    --scope project --target "$target" --payload "$payload" --state-root "$state_root"
}

install_stub_tools() {
  mkdir -p "$fixture_root/bin"
  # shellcheck disable=SC2016 # writing a script literal; $1 belongs to the generated stub
  printf '#!/usr/bin/env bash\ncase "$1" in table|choose) cat >/dev/null ;; log) printf "%%s\\n" "${!#}" ;; esac\n' >"$fixture_root/bin/gum"
  # shellcheck disable=SC2016 # writing a script literal; the expansions belong to the generated script
  printf '#!/usr/bin/env bash\nif [[ -n "${TASK_CAPTURE_PATH:-}" ]]; then printf "%%s\\n" "$*" >"$TASK_CAPTURE_PATH"; fi\n' >"$fixture_root/bin/task"
  chmod +x "$fixture_root/bin/gum"
  chmod +x "$fixture_root/bin/task"
  export PATH="$fixture_root/bin:$PATH"
  export XDG_STATE_HOME="$state_home"
  export XDG_CONFIG_HOME="$fixture_root/config"
  export XDG_CACHE_HOME="$fixture_root/cache"
  mkdir -p "$fixture_root/user-home"
  HOME="$fixture_root/user-home"
  export HOME
  previous_home="$HOME"
}

assert_posting_gates() {
  local settings_path="$1"
  assert_jq '.permissions.ask | index("Bash(gh pr comment *)") == null' "$settings_path"
  assert_jq '[.hooks.PreToolUse[] | select(.matcher == "Bash|Monitor|PowerShell") | .hooks[].command | select(test("review-trigger[.]sh"))] | length == 1' \
    "$settings_path"
  # shellcheck disable=SC2016 # $ask and $rule are jq variables, not shell expansions
  assert_jq '.permissions.ask as $ask | ["Bash(gh pr review *)", "Bash(gh issue comment *)",
    "Bash(gh pr edit *--add-reviewer*)", "Bash(gh api *comments*POST*)", "Bash(gh api *POST*reviews*)",
    "Bash(gh api *requested_reviewers*PATCH*)", "Bash(gh api *repos/*comments* -f *)", "Bash(gh api *repos/*reviews* --input *)",
    "mcp__*slack*__*send*", "mcp__*slack*__*schedule_message*"] | all(. as $rule | $ask | index($rule) != null)' "$settings_path"
  assert_jq '[(.permissions.allow + .permissions.deny)[] | select(test("^Bash[(]gh (pr (comment|review|edit)|issue|api) |^mcp__"))] | length == 0' \
    "$settings_path"
}

assert_payload_adds_only_posting_gates() {
  local payload_settings="$payload_root/.claude/settings.json"
  assert_jq '[.permissions.ask[] | select(test("^Bash[(]gh (pr|issue|api) |^mcp__") | not)] | length == 0' "$payload_settings"
  assert_jq '.permissions.allow == ["EnterWorktree", "Bash(git push:*)", "Bash(gh pr create:*)", "Bash(gh pr merge:*)"]' "$payload_settings"
  assert_jq '.permissions.deny == ["Edit(.env)", "Edit(**/.env)"] and .permissions.defaultMode == "auto"' "$payload_settings"
}

# ---------- Project install ----------

create_project_fixture() {
  mkdir -p "$project_root/.claude" "$project_root/.codex"
  printf '# Existing\n' >"$project_root/CLAUDE.md"
  printf '{"enabledPlugins":{"custom@example":true},"permissions":{"allow":["Bash(foo:*)","Bash(gh pr merge:*)"],"ask":["Bash(aws:*)"],"deny":["Read(private.txt)","Read(.env)","Read(**/*secrets*)"]}}\n' >"$project_root/.claude/settings.json"
  printf 'model = "custom"\napproval_policy = "never"\n\n[marketplaces.team]\nsource = "private"\n\n[tui]\ncustom = true\n' >"$project_root/.codex/config.toml"
}

assert_every_skill_resource_installed() {
  local payload_skill_file relative_skill_file skill_root
  while IFS= read -r -d '' payload_skill_file; do
    relative_skill_file="${payload_skill_file#"$payload_root/.agents/skills/"}"
    for skill_root in .agents/skills .claude/skills; do
      cmp -s "$payload_skill_file" "$project_root/$skill_root/$relative_skill_file" \
        || fail "skill resource missing from the installed payload: $skill_root/$relative_skill_file"
    done
  done < <(find "$payload_root/.agents/skills" -type f -print0)
}

assert_public_repo_guard_registered() {
  # shellcheck disable=SC2016 # $matcher is a jq variable, not a shell expansion
  assert_jq '[.hooks.PreToolUse[] | .matcher as $matcher | .hooks[] | select(.command | test("public-repo-guard[.]sh")) | $matcher] == ["Bash|Monitor|PowerShell"]' \
    "$project_root/.claude/settings.json"
}

test_project_install() {
  scope=project
  caller_dir="$project_root"
  run_install
  printf 'outdated project skill\n' >"$project_root/.agents/skills/write-code/SKILL.md"
  printf 'outdated project Claude skill\n' >"$project_root/.claude/skills/write-code/SKILL.md"
  run_install
  [[ "$(file_mode "$state_root")" == 0o700 ]]

  grep -Fxq '@AGENTS.md' "$project_root/CLAUDE.md"
  grep -Fxq '# Existing' "$project_root/CLAUDE.md"
  [[ "$(grep -Fxc '@AGENTS.md' "$project_root/CLAUDE.md")" -eq 1 ]]
  [[ -f "$project_root/.agents/skills/write-code/.gitignore" ]]
  [[ -f "$project_root/.claude/skills/write-code/.gitignore" ]]
  cmp -s "$payload_root/.agents/skills/write-tests/references/php.md" \
    "$project_root/.agents/skills/write-tests/references/php.md"
  cmp -s "$payload_root/.agents/skills/write-pr/assets/body-template.md" \
    "$project_root/.agents/skills/write-pr/assets/body-template.md"
  cmp -s "$payload_root/.agents/skills/write-code/SKILL.md" \
    "$project_root/.claude/skills/write-code/SKILL.md"
  assert_every_skill_resource_installed

  assert_jq '.enabledPlugins["custom@example"] == true' "$project_root/.claude/settings.json"
  assert_jq '.permissions.deny | index("Read(private.txt)") != null' "$project_root/.claude/settings.json"
  assert_jq '.permissions.allow | index("Bash(foo:*)") != null' "$project_root/.claude/settings.json"
  assert_jq '.permissions.allow | index("Bash(gh pr merge:*)") != null' "$project_root/.claude/settings.json"
  assert_jq '.permissions.ask | index("Bash(aws:*)") != null' "$project_root/.claude/settings.json"
  assert_jq '.permissions.deny | index("Read(.env)") != null and index("Read(**/*secrets*)") != null' "$project_root/.claude/settings.json"
  assert_jq '.permissions.ask | index("Bash(gh pr merge:*)") == null' "$project_root/.claude/settings.json"
  assert_jq '[.hooks.PreToolUse[] | select(.matcher == "Bash|Monitor|PowerShell") | .hooks[].command | select(test("merge-gate[.]sh"))] | length == 1' \
    "$project_root/.claude/settings.json"
  [[ -f "$project_root/.agents/hooks/merge-gate.sh" && -f "$project_root/.agents/hooks/agent_hooks/merge_gate.py" ]]
  assert_public_repo_guard_registered
  assert_jq '[.hooks.PreToolUse[] | {matcher, hook: .hooks[]} | select(.hook.command | test("release-gate[.]sh")) | [.matcher, .hook.onFailure]] == [["Bash|Monitor|PowerShell", "block"]]' \
    "$project_root/.claude/settings.json"
  [[ -f "$project_root/.agents/hooks/release-gate.sh" && -f "$project_root/.agents/hooks/agent_hooks/release_gate.py" ]]
  [[ -f "$project_root/.agents/skills/watch-pr/scripts/release.py" && -f "$project_root/.agents/skills/watch-pr/scripts/after-merge.py" ]]
  assert_jq '.permissions.deny | index("Edit(.env)") != null' "$project_root/.claude/settings.json"
  assert_posting_gates "$project_root/.claude/settings.json"
  assert_payload_adds_only_posting_gates
  assert_toml 'data["model"] == "custom"' "$project_root/.codex/config.toml"
  assert_toml 'data["marketplaces"]["team"]["source"] == "private"' "$project_root/.codex/config.toml"
  assert_toml 'data["approval_policy"] == "never"' "$project_root/.codex/config.toml"
  assert_toml 'data["tui"]["custom"] is True and data["tui"]["status_line_use_colors"] is True' "$project_root/.codex/config.toml"
  jq -e '[.hooks[][]?.hooks[].command | select(contains("$(git rev-parse --show-toplevel)/.agents/hooks/"))] | length == 8' \
    "$project_root/.codex/hooks.json" >/dev/null
  jq -e '[.hooks.PreToolUse[] | select(.matcher == "^Bash$") | .hooks[].command] | any(contains("keep-cwd.sh")) and any(contains("broad-delete.sh")) and any(contains("public-repo-guard.sh"))' \
    "$project_root/.codex/hooks.json" >/dev/null
}

test_owned_skill_pruning_and_rollback() {
  local ledger_path
  scope=project
  caller_dir="$ownership_root"
  mkdir -p "$ownership_root/.agents/skills/write-plan/assets"
  printf 'legacy\n' >"$ownership_root/.agents/skills/write-plan/assets/plan-artifact.html"
  printf 'keep\n' >"$ownership_root/.agents/skills/write-plan/assets/notes.md"
  run_install >/dev/null
  [[ ! -e "$ownership_root/.agents/skills/write-plan/assets/plan-artifact.html" ]]
  [[ -f "$ownership_root/.agents/skills/write-plan/assets/notes.md" ]]
  ledger_path="$state_root/project/$(python3 -c '
import hashlib, pathlib, sys
print(hashlib.sha256(str(pathlib.Path(sys.argv[1]).resolve()).encode()).hexdigest()[:16])
' "$ownership_root")/ownership.json"
  [[ -f "$ledger_path" ]]

  mkdir -p "$ownership_root/.agents/skills/retired-skill"
  printf 'retired\n' >"$ownership_root/.agents/skills/retired-skill/SKILL.md"
  printf 'keep\n' >"$ownership_root/.agents/skills/retired-skill/notes.md"
  mkdir -p "$ownership_root/.claude/skills/retired-adapter"
  printf 'outside\n' >"$fixture_root/retired-adapter.md"
  ln -s "$fixture_root/retired-adapter.md" "$ownership_root/.claude/skills/retired-adapter/SKILL.md"
  python3 -c '
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
data = json.loads(path.read_text())
data["owned_skill_paths"].append(".agents/skills/retired-skill/SKILL.md")
data["owned_skill_paths"].append(".claude/skills/retired-adapter/SKILL.md")
path.write_text(json.dumps(data, indent=2) + "\n")
' "$ledger_path"

  run_dry_install >/dev/null
  [[ -f "$ownership_root/.agents/skills/retired-skill/SKILL.md" ]]
  run_install >/dev/null
  [[ ! -e "$ownership_root/.agents/skills/retired-skill/SKILL.md" ]]
  [[ ! -L "$ownership_root/.claude/skills/retired-adapter/SKILL.md" ]]
  grep -Fxq 'outside' "$fixture_root/retired-adapter.md"
  [[ -f "$ownership_root/.agents/skills/retired-skill/notes.md" ]]

  run_rollback >/dev/null
  [[ -f "$ownership_root/.agents/skills/retired-skill/SKILL.md" ]]
  [[ -L "$ownership_root/.claude/skills/retired-adapter/SKILL.md" ]]
  grep -Fq '.agents/skills/retired-skill/SKILL.md' "$ledger_path"
  run_rollback >/dev/null
  [[ ! -e "$ownership_root/.agents/skills/retired-skill/SKILL.md" ]]
  [[ ! -L "$ownership_root/.claude/skills/retired-adapter/SKILL.md" ]]
  [[ -f "$ownership_root/.agents/skills/retired-skill/notes.md" ]]

  mkdir -p "$fixture_root/linked-skill"
  printf 'outside skill\n' >"$fixture_root/linked-skill/SKILL.md"
  ln -s "$fixture_root/linked-skill" "$ownership_root/.agents/skills/linked-skill"
  python3 -c '
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
data = json.loads(path.read_text())
data["owned_skill_paths"].append(".agents/skills/linked-skill/SKILL.md")
path.write_text(json.dumps(data, indent=2) + "\n")
' "$ledger_path"
  ! run_dry_install >/dev/null 2>&1 || fail 'symlinked skill parent was accepted'
  grep -Fxq 'outside skill' "$fixture_root/linked-skill/SKILL.md"
  rm "$ownership_root/.agents/skills/linked-skill"

  python3 -c '
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
data = json.loads(path.read_text())
data["owned_skill_paths"].append("../outside.md")
path.write_text(json.dumps(data, indent=2) + "\n")
' "$ledger_path"
  ! run_dry_install >/dev/null 2>&1 || fail 'unsafe ownership ledger was accepted'
  grep -Fxq 'outside' "$fixture_root/retired-adapter.md"
  caller_dir="$project_root"
}

test_upgrade_drops_the_comment_ask() {
  local target="$fixture_root/comment-ask" ledger_path
  scope=project
  caller_dir="$target"
  mkdir -p "$target"
  run_install >/dev/null
  ledger_path="$state_root/project/$(python3 -c '
import hashlib, pathlib, sys
print(hashlib.sha256(str(pathlib.Path(sys.argv[1]).resolve()).encode()).hexdigest()[:16])
' "$target")/ownership.json"
  python3 -c '
import json, pathlib, sys
ledger, settings = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
data = json.loads(ledger.read_text())
data["owned_permissions"]["ask"].append("Bash(gh pr comment *)")
ledger.write_text(json.dumps(data, indent=2) + "\n")
installed = json.loads(settings.read_text())
installed["permissions"]["ask"] += ["Bash(gh pr comment *)", "Bash(mine:*)"]
settings.write_text(json.dumps(installed, indent=2) + "\n")
' "$ledger_path" "$target/.claude/settings.json"

  run_install >/dev/null
  assert_jq '.permissions.ask | index("Bash(gh pr comment *)") == null and index("Bash(mine:*)") != null' "$target/.claude/settings.json"
  assert_posting_gates "$target/.claude/settings.json"
  caller_dir="$project_root"
}

test_rollback_restores_and_reapplies() {
  local rollback_hash payload_hash

  printf '\nrollback marker\n' >>"$project_root/AGENTS.md"
  chmod 600 "$project_root/AGENTS.md"
  rollback_hash="$(file_hash "$project_root/AGENTS.md")"
  force_install=true
  run_install
  payload_hash="$(file_hash "$project_root/AGENTS.md")"

  run_rollback
  [[ "$(file_hash "$project_root/AGENTS.md")" == "$rollback_hash" ]]
  [[ "$(file_mode "$project_root/AGENTS.md")" == 0o600 ]]
  run_rollback
  [[ "$(file_hash "$project_root/AGENTS.md")" == "$payload_hash" ]]
  force_install=false
}

test_fresh_install_rolls_back_to_nothing() {
  local first_snapshot first_snapshot_state

  mkdir -p "$fresh_root"
  caller_dir="$fresh_root"
  run_install

  first_snapshot_state="$(snapshot_history "$fresh_root" "$payload_root" | tail -n 1)"
  first_snapshot="$(printf '%s\n' "$first_snapshot_state" | cut -f 1)"
  [[ "$(printf '%s\n' "$first_snapshot_state" | cut -f 4)" -eq 0 ]]
  [[ "$(printf '%s\n' "$first_snapshot_state" | cut -f 5)" -gt 0 ]]

  run_rollback "$first_snapshot"
  [[ ! -e "$fresh_root/AGENTS.md" ]]
  run_rollback
  [[ -f "$fresh_root/AGENTS.md" ]]
  caller_dir="$project_root"
}

upgrade_keeps_users_permission_entries() {
  jq '.permissions.allow += ["Bash(release-tool:*)"]' "$release_root/resources/payload/.claude/settings.json" >"$fixture_root/release-settings"
  mv "$fixture_root/release-settings" "$release_root/resources/payload/.claude/settings.json"
  run_release_install
  jq '.permissions.allow += ["Bash(foo:*)"]' "$upgrade_root/.claude/settings.json" >"$fixture_root/user-settings"
  mv "$fixture_root/user-settings" "$upgrade_root/.claude/settings.json"
  jq '.permissions.allow -= ["Bash(release-tool:*)"]' "$release_root/resources/payload/.claude/settings.json" >"$fixture_root/release-settings"
  mv "$fixture_root/release-settings" "$release_root/resources/payload/.claude/settings.json"
  run_release_install
  assert_jq '.permissions.allow | index("Bash(release-tool:*)") == null and index("Bash(foo:*)") != null' "$upgrade_root/.claude/settings.json"
  jq '.permissions.ask += ["Bash(aws:*)"]' "$upgrade_root/.claude/settings.json" >"$fixture_root/user-settings"
  mv "$fixture_root/user-settings" "$upgrade_root/.claude/settings.json"
  run_release_install
  assert_jq '.permissions.ask | index("Bash(aws:*)") != null' "$upgrade_root/.claude/settings.json"
}

upgrade_installs_no_bytecode() {
  mkdir -p "$release_root/resources/payload/.agents/hooks/agent_hooks/__pycache__"
  printf 'bytecode' >"$release_root/resources/payload/.agents/hooks/agent_hooks/__pycache__/main.cpython-314.pyc"
  printf 'bytecode' >"$release_root/resources/payload/.agents/checks/stray.pyc"
  run_release_install
  [[ -z "$(find "$upgrade_root" -name __pycache__ -o -name '*.pyc')" ]] || fail 'install copied Python bytecode'
}

upgrade_keeps_hand_edited_files() {
  local hook_path="$1"

  printf '# local edit\n' >>"$upgrade_root/$hook_path"
  printf '# another release\n' >>"$release_root/resources/payload/$hook_path"
  run_release_install
  grep -Fxq '# local edit' "$upgrade_root/$hook_path" \
    || fail 'upgrade replaced a hand-edited managed file without confirmation'
}

upgrade_updates_global_instructions() {
  scope=global
  HOME="$upgrade_home"
  export HOME
  run_release_install
  printf '\nnext release\n' >>"$release_root/resources/payload/AGENTS.md"
  run_release_install
  grep -Fxq 'next release' "$upgrade_home/.agents/AGENTS.md" \
    || fail 'upgrade left the unmodified global instructions at their previous release'
  [[ -z "$(find "$upgrade_home" -name __pycache__ -o -name '*.pyc')" ]] || fail 'global install copied Python bytecode'
  HOME="$previous_home"
  export HOME
  scope=project
  caller_dir="$project_root"
}

test_upgrade_updates_unmodified_managed_files() {
  local hook_path='.agents/hooks/agent_hooks/main.py'

  mkdir -p "$release_root" "$upgrade_root" "$upgrade_home"
  cp -R "$repository_root/scripts" "$repository_root/resources" "$release_root/"
  scope=project
  caller_dir="$upgrade_root"
  run_release_install
  printf '# next release\n' >>"$release_root/resources/payload/$hook_path"
  run_release_install
  cmp -s "$release_root/resources/payload/$hook_path" "$upgrade_root/$hook_path" \
    || fail 'upgrade left an unmodified managed file at its previous release'

  upgrade_keeps_users_permission_entries
  upgrade_installs_no_bytecode
  upgrade_keeps_hand_edited_files "$hook_path"
  upgrade_updates_global_instructions
}

run_installed_entry_points() {
  local work="$bytecode_home/work" hooks="$bytecode_home/.agents/hooks" checks="$bytecode_home/.agents/checks"

  mkdir -p "$work"
  git -C "$work" init -q
  printf 'if (x) return;\n' >"$work/edited.ts"
  jq -nc --arg path "$work/edited.ts" --arg cwd "$work" '{session_id: "bytecode", cwd: $cwd, tool_name: "Edit", tool_input: {file_path: $path}}' >"$fixture_root/edit-event"
  jq -nc --arg cwd "$work" '{session_id: "bytecode", cwd: $cwd, tool_input: {command: "git commit --no-verify -m x"}}' >"$fixture_root/bash-event"
  (
    cd "$work"
    sh "$hooks/verify-changes.sh" before-tool <"$fixture_root/edit-event"
    sh "$hooks/verify-changes.sh" edit <"$fixture_root/edit-event"
    sh "$hooks/verify-changes.sh" turn <"$fixture_root/edit-event"
    sh "$hooks/block-no-verify.sh" <"$fixture_root/bash-event"
    bash "$hooks/migration-generator.sh" claude "$work" <"$fixture_root/edit-event"
    python3 "$checks/style-check.py" edited.ts
    python3 "$checks/structure-style-check.py" edited.ts
    python3 "$bytecode_home/.agents/skills/review-code/scripts/attribute-findings.py" --help
    python3 "$bytecode_home/.claude/skills/review-code/scripts/attribute-findings.py" --help
  ) >/dev/null 2>&1 || true
}

test_installed_entry_points_write_no_bytecode() {
  scope=global
  HOME="$bytecode_home"
  export HOME
  mkdir -p "$bytecode_home"
  run_install >/dev/null
  run_installed_entry_points
  [[ -z "$(find "$bytecode_home/.agents" "$bytecode_home/.claude" -name __pycache__ -o -name '*.pyc')" ]] \
    || fail 'an installed entry point wrote bytecode beside the installed files'
  HOME="$previous_home"
  export HOME
  scope=project
  caller_dir="$project_root"
}

test_install_removes_bytecode_caches() {
  local output cache

  scope=global
  HOME="$bytecode_home"
  export HOME
  for cache in .agents/checks .agents/hooks/agent_hooks .claude/skills/write-code; do
    mkdir -p "$bytecode_home/$cache/__pycache__"
    printf 'bytecode' >"$bytecode_home/$cache/__pycache__/stale.cpython-314.pyc"
  done
  output="$(run_install 2>&1)"
  [[ -z "$(find "$bytecode_home/.agents" "$bytecode_home/.claude" -name __pycache__)" ]] \
    || fail 'install left bytecode caches in the folders it manages'
  ! grep -q __pycache__ <<<"$output" || fail 'install reported the bytecode caches it removed'
  HOME="$previous_home"
  export HOME
  scope=project
  caller_dir="$project_root"
}

# ---------- Global install ----------

test_global_install() {
  mkdir -p "$global_root/.claude" "$global_root/.codex"
  mkdir -p "$global_root/.agents/skills/write-plan/assets"
  printf 'legacy\n' >"$global_root/.agents/skills/write-plan/assets/plan-template.md"
  printf 'keep\n' >"$global_root/.agents/skills/write-plan/assets/notes.md"
  printf '# Personal\n' >"$global_root/.claude/CLAUDE.md"
  # shellcheck disable=SC2016 # $defaults is a literal autoMode token, not a shell expansion
  printf '{"enabledPlugins":{"personal@example":true},"permissions":{"ask":["Bash(aws:*)"],"deny":["Read(.env)","Read(**/*secrets*)"]},"autoMode":{"environment":["$defaults","mine"]},"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"~/.claude/hooks/play-sound.sh"}]},{"matcher":"mine","hooks":[{"type":"command","command":"~/mine/play-sound.sh"}]}],"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"~/mine/audit.sh"}]}]}}\n' >"$global_root/.claude/settings.json"
  printf '[marketplaces.personal]\nsource = "local"\n' >"$global_root/.codex/config.toml"
  printf '{"hooks":{"PreToolUse":[{"matcher":"^(apply_patch|Edit|Write)$","hooks":[{"type":"command","command":"bash ~/.codex/hooks/migration-generator.sh","timeout":10}]}],"Stop":[{"hooks":[{"type":"command","command":"bash ~/.codex/hooks/play-sound.sh","timeout":10}]},{"hooks":[{"type":"command","command":"~/.local/bin/plannotator","timeout":345600}]}]}}\n' >"$global_root/.codex/hooks.json"

  scope=global
  HOME="$global_root"
  export HOME
  run_install
  [[ ! -e "$global_root/.agents/skills/write-plan/assets/plan-template.md" ]]
  [[ -f "$global_root/.agents/skills/write-plan/assets/notes.md" ]]
  grep -Fxq '# Personal' "$global_root/.claude/CLAUDE.md"
  printf 'outdated global skill\n' >"$global_root/.agents/skills/write-code/SKILL.md"
  printf 'outdated global Claude skill\n' >"$global_root/.claude/skills/write-code/SKILL.md"
  run_install
  cmp -s "$payload_root/.agents/skills/write-code/SKILL.md" \
    "$global_root/.agents/skills/write-code/SKILL.md"
  cmp -s "$payload_root/.agents/skills/write-code/SKILL.md" \
    "$global_root/.claude/skills/write-code/SKILL.md"
  force_install=true
  run_install
  run_install
  force_install=false

  local reference_path reference_inode
  reference_path="$global_root/.agents/skills/write-tests/references/go.md"
  reference_inode="$(file_inode "$reference_path")"
  LC_ALL=en_US.UTF-8 run_install >/dev/null
  [[ "$(file_inode "$reference_path")" == "$reference_inode" ]] \
    || fail 'global reinstall replaced a current skill file under a non-C collation'

  [[ "$(cat "$global_root/.claude/CLAUDE.md")" == '@~/.agents/AGENTS.md' ]]
  assert_jq '.permissions.ask | index("Bash(aws:*)") != null' "$global_root/.claude/settings.json"
  assert_jq '.permissions.deny | index("Read(.env)") != null and index("Read(**/*secrets*)") != null' "$global_root/.claude/settings.json"
  ! grep -Fq '# Personal' "$global_root/.claude/CLAUDE.md" \
    || fail 'global install kept the personal CLAUDE.md content'
  [[ -f "$global_root/.agents/AGENTS.md" ]]
  grep -Fq "Load matching skills from \`~/.agents/skills\`" "$global_root/.agents/AGENTS.md"
  ! grep -Fq "(.agents/skills/" "$global_root/.agents/AGENTS.md" \
    || fail 'global install left a project-relative skills path in the instructions'
  [[ -f "$global_root/.codex/AGENTS.md" ]]
  cmp -s "$global_root/.agents/AGENTS.md" "$global_root/.codex/AGENTS.md" \
    || fail 'global install left the shared and Codex instructions out of sync'
  [[ -d "$global_root/.agents/skills/write-code" ]]
  cmp -s "$payload_root/.agents/skills/write-plan/references/change-stack.md" \
    "$global_root/.agents/skills/write-plan/references/change-stack.md"

  cmp -s "$payload_root/.agents/skills/write-plan/references/change-stack.md" \
    "$global_root/.claude/skills/write-plan/references/change-stack.md" \
    || fail 'global install left a Claude skill without its references'

  assert_jq '.enabledPlugins["personal@example"] == true' "$global_root/.claude/settings.json"
  assert_jq '.syncClaudeAiPlugins == false' "$global_root/.claude/settings.json"
  assert_posting_gates "$global_root/.claude/settings.json"
  # shellcheck disable=SC2016 # $defaults is a literal autoMode token, not a shell expansion
  assert_jq '.autoMode.environment == ["$defaults", "mine"]' "$global_root/.claude/settings.json"
  # shellcheck disable=SC2016 # $defaults is a literal autoMode token, not a shell expansion
  assert_jq '.autoMode.allow[0] == "$defaults"' "$global_root/.claude/settings.json"
  assert_jq '[.autoMode.allow[] | select(test("Plannotator"))] | length == 1' "$global_root/.claude/settings.json"
  assert_jq '[.hooks.Stop[].hooks[].command | select(test("[.]agents/hooks/play-sound[.]sh"))] | length == 0' \
    "$global_root/.claude/settings.json"
  assert_jq '[.hooks.Stop[].hooks[].command | select(test("[.]claude/hooks/"))] | length == 0' \
    "$global_root/.claude/settings.json"
  assert_jq '[.hooks.Stop[].hooks[].command | select(test("mine/play-sound[.]sh"))] | length == 1' \
    "$global_root/.claude/settings.json"
  assert_jq '[.hooks.PreToolUse[].hooks[].command | select(test("mine/audit[.]sh"))] | length == 1' \
    "$global_root/.claude/settings.json"
  local payload_hook_count
  payload_hook_count="$(jq '[.hooks[][].hooks[].command | select(contains(".agents/hooks/"))] | length' "$payload_root/.claude/settings.json")"
  assert_jq "[.hooks[][].hooks[].command | select(contains(\".agents/hooks/\"))] | length == $payload_hook_count" \
    "$global_root/.claude/settings.json"
  assert_toml 'data["marketplaces"]["personal"]["source"] == "local"' "$global_root/.codex/config.toml"
  jq -e '[.hooks[][]?.hooks[].command | select(contains("$HOME/.agents/hooks/"))] | length == 8' \
    "$global_root/.codex/hooks.json" >/dev/null
  jq -e '[.hooks[][]?.hooks[].command | select(contains(".codex/hooks/"))] | length == 0' \
    "$global_root/.codex/hooks.json" >/dev/null
  jq -e '[.hooks[][]?.hooks[].command | select(contains("plannotator"))] | length == 1' \
    "$global_root/.codex/hooks.json" >/dev/null
  jq -e '[.hooks[][]?.hooks[].command | select(contains("$(git rev-parse --show-toplevel)/.agents/hooks/"))] | length == 0' \
    "$global_root/.codex/hooks.json" >/dev/null
}

rex_hook_command() {
  printf "/bin/sh -c 'rex __internal session-start --agent %s%s 2>/dev/null || true'" "$1" "$2"
}

write_rex_fixture() {
  local naming_flag="$1"
  rm -rf "$rex_root"
  mkdir -p "$rex_root/.claude/skills/rex" "$rex_root/.agents/skills/rex" "$rex_root/.codex"
  jq -n --arg command "$(rex_hook_command claude "$naming_flag")" \
    '{hooks: {SessionStart: [{matcher: "", hooks: [{type: "command", command: "mine/start.sh"}]}, {hooks: [{type: "command", command: $command, timeout: 5}]}]}}' \
    >"$rex_root/.claude/settings.json"
  jq -n --arg command "$(rex_hook_command codex "$naming_flag")" \
    '{hooks: {SessionStart: [{hooks: [{type: "command", command: $command, timeout: 5, statusMessage: "Loading Rex terminal context"}]}]}}' \
    >"$rex_root/.codex/hooks.json"
  local stub
  for stub in "$rex_root/.claude/skills/rex/SKILL.md" "$rex_root/.agents/skills/rex/SKILL.md"; do
    # shellcheck disable=SC2016 # the backticks are Markdown in the stub, not command substitution
    printf -- '---\nname: rex\nmetadata:\n  rex-stub: "2"\n---\n\nRun `rex __internal skill%s` and follow the guide it prints.\n' "$naming_flag" >"$stub"
  done
}

rex_files() {
  printf '%s\n' "$rex_root/.claude/settings.json" "$rex_root/.codex/hooks.json" \
    "$rex_root/.claude/skills/rex/SKILL.md" "$rex_root/.agents/skills/rex/SKILL.md"
}

rex_hashes() {
  local path
  while IFS= read -r path; do file_hash "$path"; done < <(rex_files)
}

hook_commands() {
  jq -r '[.hooks.SessionStart[].hooks[].command] | join("\n")' "$1"
}

assert_rex_naming_off() {
  grep -Fxq "$(rex_hook_command claude ' --feature-session-naming=false')" <(hook_commands "$rex_root/.claude/settings.json") \
    || fail "$1: Claude's Rex hook: $(hook_commands "$rex_root/.claude/settings.json")"
  grep -Fxq "$(rex_hook_command codex ' --feature-session-naming=false')" <(hook_commands "$rex_root/.codex/hooks.json") \
    || fail "$1: Codex's Rex hook: $(hook_commands "$rex_root/.codex/hooks.json")"
  local stub
  for stub in "$rex_root/.claude/skills/rex/SKILL.md" "$rex_root/.agents/skills/rex/SKILL.md"; do
    # shellcheck disable=SC2016 # the backticks are Markdown in the stub, not command substitution
    grep -Fq 'Run `rex __internal skill --feature-session-naming=false` and follow' "$stub" || fail "$1: $stub"
  done
}

oldest_snapshot() {
  python3 "$repository_root/scripts/state.py" history \
    --scope "$scope" --target "$1" --payload "$payload_root" --state-root "$state_root" | tail -n 1 | cut -f 1
}

rex_install_turns_naming_off_and_rollback_restores_it() {
  local original_hashes
  write_rex_fixture ''
  original_hashes="$(rex_hashes)"
  run_install >/dev/null
  assert_rex_naming_off 'a global install left Rex naming on'
  grep -Fxq 'mine/start.sh' <(hook_commands "$rex_root/.claude/settings.json") || fail 'turning off Rex naming changed another hook'
  assert_jq '[.hooks.UserPromptSubmit[].hooks[].command | select(test("session-name[.]sh"))] | length == 1' "$rex_root/.claude/settings.json"
  assert_jq '[.hooks.SessionStart[].hooks[].command | select(test("session-name[.]sh"))] | length == 1' "$rex_root/.claude/settings.json"

  run_install >/dev/null
  [[ "$(cat "$(rex_files | head -n 1)" | grep -o -- '--feature-session-naming' | wc -l | tr -d ' ')" == 1 ]] \
    || fail "a second install repeated Rex's naming flag"

  printf '\nlocal edit\n' >>"$rex_root/.agents/hooks/session-name.sh"
  force_install=true
  run_install >/dev/null
  force_install=false
  run_rollback >/dev/null
  grep -Fq 'local edit' "$rex_root/.agents/hooks/session-name.sh" || fail 'rolling back the newest install did not restore its snapshot'
  assert_rex_naming_off 'rolling back the newest of two installs turned Rex naming back on'
  assert_jq '[.hooks.UserPromptSubmit[].hooks[].command | select(test("session-name[.]sh"))] | length == 1' "$rex_root/.claude/settings.json"

  run_rollback "$(oldest_snapshot "$rex_root")" >/dev/null
  [[ "$(rex_hashes)" == "$original_hashes" ]] || fail "rollback left Rex's hooks or stubs changed"
}

rex_rollback_keeps_what_rex_changed_after_the_install() {
  local original_hashes rollback_output
  write_rex_fixture ''
  original_hashes="$(rex_hashes)"
  rm -rf "$state_root/global"
  run_install >/dev/null
  printf 'A newer Rex rewrote this stub.\n' >>"$rex_root/.claude/skills/rex/SKILL.md"
  jq '.hooks.SessionStart[1].hooks[0].command = "/bin/sh -c '"'"'rex __internal session-start --agent claude --newer 2>/dev/null || true'"'"'"' \
    "$rex_root/.claude/settings.json" >"$fixture_root/rewritten" && mv "$fixture_root/rewritten" "$rex_root/.claude/settings.json"
  rollback_output="$(run_rollback "$(oldest_snapshot "$rex_root")" 2>&1)"
  grep -Fq 'A newer Rex rewrote this stub.' "$rex_root/.claude/skills/rex/SKILL.md" \
    || fail 'rollback replaced a Rex stub that changed after the install'
  grep -Fq -- '--agent claude --newer' <(hook_commands "$rex_root/.claude/settings.json") \
    || fail "rollback replaced Claude's Rex hook that changed after the install: $(hook_commands "$rex_root/.claude/settings.json")"
  [[ "$(rex_hashes | sed -n 2p)" == "$(sed -n 2p <<<"$original_hashes")" ]] || fail "rollback left the unchanged Codex hook flagged"
  [[ "$(rex_hashes | sed -n 4p)" == "$(sed -n 4p <<<"$original_hashes")" ]] || fail 'rollback left the unchanged shared stub flagged'
  grep -Fq '.claude/skills/rex/SKILL.md' <<<"$rollback_output" || fail "rollback did not say it left the changed stub: $rollback_output"
  grep -Fq '.claude/settings.json' <<<"$rollback_output" || fail "rollback did not say it left the changed hook: $rollback_output"
}

rex_naming_values_end_up_false() {
  local original_hashes
  write_rex_fixture ' --feature-session-naming=true'
  run_install >/dev/null
  assert_rex_naming_off 'naming set to true was kept'

  write_rex_fixture ' --feature-session-naming=false'
  original_hashes="$(rex_hashes)"
  run_install >/dev/null
  assert_rex_naming_off 'naming already off was changed'
  [[ "$(rex_hashes | sed -n 3,4p)" == "$(sed -n 3,4p <<<"$original_hashes")" ]] || fail 'stubs with naming already off were rewritten'
}

rex_absent_adds_nothing() {
  rm -rf "$rex_root"
  mkdir -p "$rex_root/.claude"
  printf '{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"mine/start.sh"}]}]}}\n' >"$rex_root/.claude/settings.json"
  run_install >/dev/null
  ! grep -Fq 'feature-session-naming' "$rex_root/.claude/settings.json" || fail 'the naming flag was added without a Rex hook'
  [[ ! -e "$rex_root/.claude/skills/rex" && ! -e "$rex_root/.agents/skills/rex" ]] || fail 'a Rex skill stub was created without Rex'
}

test_rex_session_naming_is_turned_off() {
  scope=global
  HOME="$rex_root"
  export HOME

  rex_install_turns_naming_off_and_rollback_restores_it
  rex_rollback_keeps_what_rex_changed_after_the_install
  rex_naming_values_end_up_false
  rex_absent_adds_nothing

  HOME="$previous_home"
  export HOME
  scope=project
}

test_project_install_skips_the_ask_while_rex_names_sessions() {
  local rex_project="$fixture_root/rex-project" install_output user_hashes

  write_rex_fixture ''
  user_hashes="$(rex_hashes)"
  mkdir -p "$rex_project/.claude"
  # shellcheck disable=SC2016 # a literal hook command, expanded by Claude Code, not this shell
  printf '{"hooks":{"UserPromptSubmit":[{"hooks":[{"type":"command","command":"sh \\"$CLAUDE_PROJECT_DIR/.agents/hooks/session-name.sh\\" prompt"}]}]}}\n' \
    >"$rex_project/.claude/settings.json"
  HOME="$rex_root"
  export HOME
  scope=project
  caller_dir="$rex_project"
  install_output="$(run_install 2>&1)"
  ! grep -Fq 'session-name.sh' "$rex_project/.claude/settings.json" \
    || fail 'a project install asked for names while user-scope Rex still asks for slugs'
  [[ "$(grep -c 'session-name' <<<"$install_output")" == 1 ]] || fail "the skipped ask was not reported in one line: $install_output"
  [[ "$(rex_hashes)" == "$user_hashes" ]] || fail 'a project install changed user-scope Rex files'

  scope=global
  run_install >/dev/null
  scope=project
  run_install >/dev/null
  assert_jq '[.hooks.UserPromptSubmit[].hooks[].command | select(test("session-name[.]sh"))] | length == 1' "$rex_project/.claude/settings.json"

  HOME="$previous_home"
  export HOME
  caller_dir="$project_root"
}

test_doctor_passes_on_the_installed_project() {
  scope=project
  caller_dir="$project_root"
  "$repository_root/scripts/doctor.sh" "$scope" "$caller_dir" >/dev/null
}

# ---------- Version state ----------

test_version_rollback_removes_new_paths() {
  local version_one_payload="$fixture_root/version-one-payload"
  local version_two_payload="$fixture_root/version-two-payload"
  local first_version_snapshot

  mkdir -p "$version_target" "$version_one_payload" "$version_two_payload"
  printf 'one\n' >"$version_one_payload/one.txt"
  first_version_snapshot="$(python3 "$repository_root/scripts/state.py" snapshot \
    --scope project --target "$version_target" --payload "$version_one_payload" --state-root "$state_root")"
  printf 'installed one\n' >"$version_target/one.txt"

  printf 'one\n' >"$version_two_payload/one.txt"
  printf 'two\n' >"$version_two_payload/two.txt"
  python3 "$repository_root/scripts/state.py" snapshot \
    --scope project --target "$version_target" --payload "$version_two_payload" --state-root "$state_root" >/dev/null
  printf 'installed two\n' >"$version_target/two.txt"

  python3 "$repository_root/scripts/state.py" rollback \
    --scope project --target "$version_target" --payload "$version_two_payload" \
    --state-root "$state_root" --snapshot-id "$first_version_snapshot" >/dev/null
  [[ ! -e "$version_target/one.txt" && ! -e "$version_target/two.txt" ]]
}

# ---------- Refusals ----------

test_invalid_json_is_refused() {
  mkdir -p "$invalid_root/.claude"
  printf '{invalid\n' >"$invalid_root/.claude/settings.json"
  scope=project
  caller_dir="$invalid_root"
  ! run_install >/dev/null 2>&1 || fail 'invalid JSON install succeeded'
  grep -Fxq '{invalid' "$invalid_root/.claude/settings.json"
}

test_incompatible_toml_is_refused() {
  mkdir -p "$inline_root/.codex"
  printf 'tui = { notifications = true }\n' >"$inline_root/.codex/config.toml"
  caller_dir="$inline_root"
  ! run_install >/dev/null 2>&1 || fail 'incompatible TOML install succeeded'
  assert_toml 'data["tui"]["notifications"] is True' "$inline_root/.codex/config.toml"
}

test_symlinked_target_is_refused() {
  mkdir -p "$symlink_root/.codex" "$outside_root"
  printf 'outside instructions\n' >"$outside_root/AGENTS.md"
  ln -s "$outside_root/AGENTS.md" "$symlink_root/.codex/AGENTS.md"
  scope=global
  HOME="$symlink_root"
  export HOME
  force_install=true
  ! run_install >/dev/null 2>&1 || fail 'symlink install succeeded'
  [[ -L "$symlink_root/.codex/AGENTS.md" ]]
  grep -Fxq 'outside instructions' "$outside_root/AGENTS.md"
  force_install=false
  HOME="$previous_home"
  export HOME
}

test_task_runner_handoff() {
  export TASK_CAPTURE_PATH="$fixture_root/task-call"
  (cd "$project_root" && "$repository_root/bin/ai-context" install --global --dry-run)
  grep -Fq 'CALLER_DIR=' "$fixture_root/task-call"
  grep -Fq 'install' "$fixture_root/task-call"
  ! (cd "$project_root" && "$repository_root/bin/ai-context" install --global --project >/dev/null 2>&1) \
    || fail 'conflicting scopes were accepted'
}

main() {
  install_stub_tools
  create_project_fixture

  test_project_install
  test_owned_skill_pruning_and_rollback
  test_upgrade_drops_the_comment_ask
  test_rollback_restores_and_reapplies
  test_fresh_install_rolls_back_to_nothing
  test_upgrade_updates_unmodified_managed_files
  test_global_install
  test_rex_session_naming_is_turned_off
  test_project_install_skips_the_ask_while_rex_names_sessions
  test_installed_entry_points_write_no_bytecode
  test_install_removes_bytecode_caches
  test_doctor_passes_on_the_installed_project
  test_version_rollback_removes_new_paths
  test_invalid_json_is_refused
  test_incompatible_toml_is_refused
  test_symlinked_target_is_refused
  test_task_runner_handoff

  printf 'installer tests passed\n'
}

main "$@"
