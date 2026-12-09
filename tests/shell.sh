#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root

error() {
  printf '%s\n' "$*" >&2
}

collect_scripts() {
  printf '%s\0' "$repository_root/bin/ai-context"
  find "$repository_root/scripts" "$repository_root/tests" "$repository_root/resources/payload/.agents/skills" -type f -name '*.sh' -print0 | sort -z
}

main() {
  if ! command -v shellcheck >/dev/null 2>&1; then
    error 'shellcheck is required: https://www.shellcheck.net/'
    return 1
  fi

  local scripts=()
  local script
  while IFS= read -r -d '' script; do
    scripts+=("$script")
  done < <(collect_scripts)

  local isolated_with_bytecode
  isolated_with_bytecode="$(grep -n -E 'python3 -I( |$)' "$repository_root"/tests/*.sh | grep -v -E '^[^:]*/shell\.sh:|python3 -I (-B|-S|-X)|-I \$|failure .python3 -I' || true)"
  if [[ -n "$isolated_with_bytecode" ]]; then
    error 'python3 -I ignores PYTHONDONTWRITEBYTECODE, so tests that run it must add -B:' "$isolated_with_bytecode"
    return 1
  fi

  local scripts_with_bytecode
  scripts_with_bytecode="$(grep -rn -E 'python3 "[$]repository_root/scripts/' "$repository_root/scripts" "$repository_root/bin" || true)"
  if [[ -n "$scripts_with_bytecode" ]]; then
    error 'the installer runs from the checkout, so its Python calls must add -B to keep caches out of it:' "$scripts_with_bytecode"
    return 1
  fi

  shellcheck "${scripts[@]}"
  if command -v shfmt >/dev/null 2>&1; then
    shfmt -d -i 2 -ci -bn "${scripts[@]}"
  fi
  printf 'shell tests passed (%d scripts)\n' "${#scripts[@]}"
}

main "$@"
