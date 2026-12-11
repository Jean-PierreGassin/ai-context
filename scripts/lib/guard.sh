#!/usr/bin/env bash
# shellcheck disable=SC2154 # set by the sourcing script: payload_root, is_dry_run

guarded_repositories_file() {
  printf '%s/agents/guarded-repositories\n' "${XDG_CONFIG_HOME:-$HOME/.config}"
}

place_public_repo_guard() {
  local repository="$1" hooks_directory visibility
  local shim="$payload_root/.agents/hooks/public-repo-pre-push.sh"
  if ! hooks_directory="$(git -C "$repository" rev-parse --path-format=absolute --git-path hooks 2>/dev/null)"; then
    record_failure "not a git repository: $repository"
    return 0
  fi
  visibility="$(sh "$payload_root/.agents/hooks/public-repo-guard.sh" visibility "$repository" </dev/null)"
  case "$visibility" in
    private | internal)
      record_skip "no pre-push guard for $repository: its origin is $visibility"
      return 0
      ;;
  esac

  local target="$hooks_directory/pre-push" chained="$hooks_directory/pre-push.chained"
  if [[ -f "$target" ]] && cmp -s "$shim" "$target"; then return 0; fi
  if [[ -f "$target" ]] && grep -Fq 'public-repo-guard.sh' "$target"; then
    record_change "updated $target"
  elif [[ -e "$target" && -e "$chained" ]]; then
    record_failure "both $target and $chained exist; merge them into one, then retry"
    return 0
  else
    record_change "installed $target"
  fi
  if [[ "$is_dry_run" == true ]]; then return 0; fi

  mkdir -p "$hooks_directory"
  if [[ -e "$target" ]] && ! grep -Fq 'public-repo-guard.sh' "$target"; then mv "$target" "$chained"; fi
  cp "$shim" "$target"
  chmod +x "$target"
}

place_listed_public_repo_guards() {
  local list repository
  list="$(guarded_repositories_file)"
  [[ -f "$list" ]] || return 0
  while IFS= read -r repository <&3; do
    case "$repository" in '' | '#'*) continue ;; esac
    place_public_repo_guard "$repository" </dev/null
  done 3<"$list"
}
