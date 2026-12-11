#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(cd -- "$(mktemp -d "${TMPDIR:-/tmp}/ai-context-guard-enable-test.XXXXXX")" && pwd -P)"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly stub_bin="$temporary_root/stub-bin"
export HOME="$temporary_root/home"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_CACHE_HOME="$temporary_root/cache"
export XDG_STATE_HOME="$temporary_root/state"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com
export PATH="$stub_bin:$PATH"
readonly guarded="$XDG_CONFIG_HOME/agents/guarded-repositories"

mkdir -p "$stub_bin" "$HOME" "$XDG_CONFIG_HOME/agents"
: >"$GIT_CONFIG_GLOBAL"
printf 'acme\n' >"$XDG_CONFIG_HOME/agents/public-denylist"

cat >"$stub_bin/gh" <<'EOF'
#!/usr/bin/env bash
case "$1 $2 $3" in
  'repo view example/open-'*) printf 'PUBLIC\n' ;;
  'repo view example/closed-'*) printf 'PRIVATE\n' ;;
  *) exit 1 ;;
esac
EOF
chmod +x "$stub_bin/gh"

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

make_repository() {
  local name="$1" visibility="$2" directory="$temporary_root/$1"
  local url="https://github.com/example/$visibility-$name.git"

  git init -q --bare -b main "$directory.git"
  git init -q -b main "$directory"
  git config --global url."$directory.git".insteadOf "$url"
  printf 'hello\n' >"$directory/README.md"
  git -C "$directory" add README.md
  git -C "$directory" commit -q -m start
  git -C "$directory" remote add origin "$url"
  git -C "$directory" push -q origin main
  printf '%s\n' "$directory"
}

push_line() {
  local directory="$1" line="$2"

  printf '%s\n' "$line" >>"$directory/README.md"
  git -C "$directory" commit -qam "Add $line"

  if git -C "$directory" push origin main 2>&1; then
    printf 'PUSHED\n'
  else
    printf 'REFUSED\n'
    git -C "$directory" reset -q --hard HEAD~1
  fi
}

enable() {
  "$repository_root/bin/ai-context" guard enable "$@" 2>&1
}

install_global() {
  "$repository_root/scripts/install.sh" global "$HOME" false "$1" false false 2>&1
}

waiting_repository="$(make_repository waiting open)"
mkfifo "$temporary_root/open-input"
sleep 10 >"$temporary_root/open-input" &
input_holder=$!
enable "$waiting_repository" <"$temporary_root/open-input" >/dev/null
expect 'enabling does not wait for input nobody types' 'answered' "$(kill "$input_holder" 2>/dev/null && printf answered || printf 'waited for input')"
wait "$input_holder" 2>/dev/null || true
rm "$guarded"

open_repository="$(make_repository first open)"
expect 'enabling a public repository places the hook' 'pre-push' "$(enable "$open_repository")"
expect 'the repository is listed once' '^1$' "$(grep -cFx "$open_repository" "$guarded")"
output="$(push_line "$open_repository" 'clean line')"
expect 'a missing guard refuses the push' 'REFUSED' "$output"
expect 'a missing guard says how to install it' 'ai-context install --global' "$output"

install_global false >/dev/null
expect 'a clean push goes through once installed' 'PUSHED' "$(push_line "$open_repository" 'plain words')"
expect 'a listed term is refused' 'README\.md:[0-9]+ matches "acme".*REFUSED' "$(push_line "$open_repository" 'about acme')"

enable "$(dirname "$open_repository/README.md")/." >/dev/null
expect 'enabling again keeps one entry' '^1$' "$(grep -cFx "$open_repository" "$guarded")"

chained_repository="$(make_repository second open)"
cat >"$chained_repository/.git/hooks/pre-push" <<EOF
#!/bin/sh
cat >"$temporary_root/chained-input"
exit "\$(cat "$temporary_root/chained-status" 2>/dev/null || printf 0)"
EOF
chmod +x "$chained_repository/.git/hooks/pre-push"
enable "$chained_repository" >/dev/null
expect 'an existing hook is kept for chaining' 'yes' "$([[ -x "$chained_repository/.git/hooks/pre-push.chained" ]] && printf yes || printf no)"
expect 'a clean push runs the existing hook' 'PUSHED' "$(push_line "$chained_repository" 'plain words')"
expect 'the existing hook reads the same refs' 'refs/heads/main' "$(cat "$temporary_root/chained-input")"
printf 1 >"$temporary_root/chained-status"
expect 'the existing hook can still refuse' 'REFUSED' "$(push_line "$chained_repository" 'more plain words')"

hooks_path_repository="$(make_repository third open)"
git -C "$hooks_path_repository" config core.hooksPath "$temporary_root/shared-hooks"
enable "$hooks_path_repository" >/dev/null
expect 'the configured hooks path gets the hook' 'yes' "$([[ -x "$temporary_root/shared-hooks/pre-push" ]] && printf yes || printf no)"
expect 'a listed term is refused through the hooks path' 'REFUSED' "$(push_line "$hooks_path_repository" 'about acme')"

private_repository="$(make_repository fourth closed)"
expect 'a private repository is listed without a hook' 'private' "$(enable "$private_repository")"
expect 'a private repository has no hook' 'no' "$([[ -e "$private_repository/.git/hooks/pre-push" ]] && printf yes || printf no)"

listed_repository="$(make_repository fifth open)"
printf '%s\n' "$listed_repository" >>"$guarded"
install_global true >/dev/null
expect 'a dry run places nothing' 'no' "$([[ -e "$listed_repository/.git/hooks/pre-push" ]] && printf yes || printf no)"
expect 'a global install previews the hook' 'pre-push' "$(install_global true)"
install_global false >/dev/null
expect 'a global install places hooks in listed repositories' 'REFUSED' "$(push_line "$listed_repository" 'about acme')"

expect 'enabling a folder outside git fails' 'not a git repository' "$(enable "$temporary_root" || true)"

if ((failures > 0)); then
  exit 1
fi

printf 'guard-enable tests passed\n'
