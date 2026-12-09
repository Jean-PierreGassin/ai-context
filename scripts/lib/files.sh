#!/usr/bin/env bash
# shellcheck disable=SC2154 # set by the sourcing script: is_dry_run, force_install, is_interactive, target_root, temporary_root

payload_files() {
  find "$1" -name __pycache__ -prune -o -type f ! -name '*.pyc' -print0 | sort -z
}

ensure_directory() {
  [[ "$is_dry_run" == true ]] || mkdir -p "$1"
}

reject_unsafe_target() {
  local target_path="$1" display_path="$2"
  if [[ -L "$target_path" ]]; then
    record_failure "refused symlink at $display_path"
    return 0
  fi
  if [[ -d "$target_path" ]]; then
    record_failure "refused directory at file path $display_path"
    return 0
  fi
  return 1
}

reject_symlinked_parent() {
  local target_path="$1" stop_at="$2" described_path="$3" parent_path
  parent_path="$(dirname "$target_path")"
  while [[ "$parent_path" != "$stop_at" && "$parent_path" != / ]]; do
    if [[ -L "$parent_path" ]]; then
      record_failure "refused symlinked parent for $described_path"
      return 0
    fi
    parent_path="$(dirname "$parent_path")"
  done
  return 1
}

remove_empty_parents() {
  local parent_path="$1" stop_at="$2"
  while [[ "$parent_path" != "$stop_at" ]]; do
    rmdir "$parent_path" 2>/dev/null || break
    parent_path="$(dirname "$parent_path")"
  done
}

atomic_copy() {
  local source_path="$1" target_path="$2" temporary_path
  ensure_directory "$(dirname "$target_path")"
  temporary_path="$(mktemp "$(dirname "$target_path")/.ai-context.XXXXXX")"
  if ! cp -p "$source_path" "$temporary_path"; then
    rm -f -- "$temporary_path"
    return 1
  fi
  if [[ -f "$target_path" ]]; then
    if ! python3 -c 'import os, stat, sys; os.chmod(sys.argv[2], stat.S_IMODE(os.stat(sys.argv[1]).st_mode))' "$target_path" "$temporary_path"; then
      rm -f -- "$temporary_path"
      return 1
    fi
  fi
  mv "$temporary_path" "$target_path"
}

match_file_mode() {
  python3 -c 'import os, stat, sys; os.chmod(sys.argv[2], stat.S_IMODE(os.stat(sys.argv[1]).st_mode))' "$1" "$2"
}

should_replace() {
  local relative_path="$1" response
  if [[ "$force_install" == true || "$is_dry_run" == true ]]; then return 0; fi
  if [[ "$is_interactive" == false || ! -t 0 ]]; then return 1; fi
  if command -v gum >/dev/null 2>&1; then
    gum confirm "Replace changed managed file $relative_path?" --default=false
    return
  fi
  printf 'Replace changed managed file %s? [y/N] ' "$relative_path" >&2
  read -r response
  [[ "$response" == y || "$response" == Y || "$response" == yes || "$response" == YES ]]
}

absolutise_agents_paths() {
  local source_path="$1" rewritten_path="$2"
  sed -e "s|\`\.agents/|\`~/.agents/|g" -e "s|(\.agents/|(~/.agents/|g" "$source_path" >"$rewritten_path"
  match_file_mode "$source_path" "$rewritten_path"
}

record_installed_path() {
  if [[ "$is_dry_run" == true ]]; then return 0; fi
  printf '%s\n' "${1#"$target_root/"}" >>"$temporary_root/installed-paths"
}

is_unchanged_since_install() {
  local target_path="$1" recorded_sha actual_sha
  recorded_sha="$(awk -F '\t' -v path="${target_path#"$target_root/"}" '$2 == path {print $1; exit}' \
    "$temporary_root/installed-hashes")"
  [[ -n "$recorded_sha" ]] || return 1
  actual_sha="$(file_git_blob_sha "$target_path")"
  [[ "$actual_sha" == "$recorded_sha" ]]
}

copy_managed_file() {
  local source_path="$1" target_path="$2" display_path="$3"
  if reject_unsafe_target "$target_path" "$display_path"; then return 0; fi
  if [[ -f "$target_path" ]] && cmp -s "$source_path" "$target_path"; then
    record_installed_path "$target_path"
    return 0
  fi
  if [[ ! -e "$target_path" ]]; then
    record_change "installed $display_path"
  elif is_unchanged_since_install "$target_path"; then
    record_change "updated $display_path"
  elif should_replace "$display_path"; then
    record_change "replaced $display_path"
  else
    record_skip "left existing $display_path unchanged"
    return 0
  fi
  if [[ "$is_dry_run" == true ]]; then return 0; fi
  atomic_copy "$source_path" "$target_path"
  record_installed_path "$target_path"
}

copy_managed_skill_file() {
  local source_path="$1" target_path="$2" display_path="$3"
  if reject_unsafe_target "$target_path" "$display_path"; then return 0; fi
  if [[ -f "$target_path" ]] && cmp -s "$source_path" "$target_path"; then return 0; fi
  if [[ -e "$target_path" ]]; then
    record_change "updated $display_path"
  else
    record_change "installed $display_path"
  fi
  if [[ "$is_dry_run" == true ]]; then return 0; fi
  atomic_copy "$source_path" "$target_path"
}

ensure_import() {
  local target_path="$1" import_line="$2" display_path="$3" imported_path
  if reject_unsafe_target "$target_path" "$display_path"; then return 0; fi
  if [[ -f "$target_path" ]] && awk -v import="$import_line" '
    BEGIN { fenced = 0; found = 0 }
    /^```/ { fenced = !fenced; next }
    !fenced && index($0, import) { found = 1 }
    END { exit found ? 0 : 1 }
  ' "$target_path"; then return 0; fi
  record_change "added $import_line to $display_path"
  if [[ "$is_dry_run" == true ]]; then return 0; fi
  imported_path="$temporary_root/imported-markdown"
  printf '%s\n' "$import_line" >"$imported_path"
  if [[ -f "$target_path" ]]; then
    printf '\n' >>"$imported_path"
    sed '/./,$!d' "$target_path" >>"$imported_path"
  else
    chmod 644 "$imported_path"
  fi
  atomic_copy "$imported_path" "$target_path"
  rm -f "$imported_path"
}
