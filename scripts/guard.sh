#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
readonly payload_root="$repository_root/resources/payload"
source "$repository_root/scripts/lib.sh"

# shellcheck disable=SC2034 # read by record_change and the guard functions in the sourced libraries
scope=global is_dry_run=false is_planning=false is_verbose=true
changed_count=0
skipped_count=0
failure_count=0

fail() {
  printf 'ai-context: %s\n' "$1" >&2
  exit 1
}

enable() {
  local requested="$1" repository list
  repository="$(git -C "$requested" rev-parse --show-toplevel 2>/dev/null)" || fail "not a git repository: $requested"
  list="$(guarded_repositories_file)"
  mkdir -p "$(dirname "$list")"
  touch "$list"
  if ! grep -Fxq "$repository" "$list"; then
    printf '%s\n' "$repository" >>"$list"
    info "listed $repository in $list"
  fi

  place_public_repo_guard "$repository"
  if [[ ! -f "$HOME/.agents/hooks/public-repo-guard.sh" ]]; then
    warn 'the guard itself is not installed yet: run ai-context install --global, or pushes from this repository are refused'
  fi
  [[ "$failure_count" -eq 0 ]]
}

main() {
  [[ "${1:-}" == enable && $# -eq 2 ]] || fail 'usage: ai-context guard enable <path>'
  enable "$2"
}

main "$@"
