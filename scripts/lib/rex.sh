#!/usr/bin/env bash
# shellcheck disable=SC2154 # set by the sourcing script: is_dry_run, target_root, temporary_root

# shellcheck disable=SC2034 # read by install.sh, which SC2034 cannot see across
readonly rex_skill_stub='.claude/skills/rex/SKILL.md'

disable_rex_skill_naming() {
  local display_path="$1$rex_skill_stub" stub_path="$target_root/$rex_skill_stub" content updated
  local guide='rex __internal skill' flag='--feature-session-naming'
  local flagged="\`$guide $flag=false\`"
  [[ -f "$stub_path" && ! -L "$stub_path" ]] || return 0
  content="$(cat "$stub_path" && printf x)"
  content="${content%x}"
  [[ "$content" == *rex-stub:* ]] || return 0
  updated="${content//"\`$guide\`"/"$flagged"}"
  updated="${updated//"\`$guide $flag=true\`"/"$flagged"}"
  updated="${updated//"\`$guide $flag\`"/"$flagged"}"
  [[ "$updated" != "$content" ]] || return 0
  record_change "turned off Rex session naming in $display_path"
  if [[ "$is_dry_run" == true ]]; then return 0; fi
  printf '%s' "$updated" >"$temporary_root/rex-skill-stub"
  atomic_copy "$temporary_root/rex-skill-stub" "$stub_path"
  rm -f "$temporary_root/rex-skill-stub"
}
