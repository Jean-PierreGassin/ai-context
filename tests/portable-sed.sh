#!/usr/bin/env bash
set -euo pipefail

unset CDPATH CLAUDE_ENV_FILE
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-portable-sed-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/portable-sed.sh"
readonly gnu="$temporary_root/gnu"
readonly bsd="$temporary_root/bsd"
readonly session_env="$temporary_root/config/session-env/session"
readonly system_path="$PATH"
export HOME="$temporary_root" CLAUDE_CONFIG_DIR="$temporary_root/config"

mkdir -p "$gnu" "$bsd" "$session_env"
cat >"$gnu/sed" <<'EOF'
#!/bin/sh
[ "$1" = --version ] && echo "sed (GNU sed) 4.9"
EOF
cat >"$bsd/sed" <<'EOF'
#!/bin/sh
echo "sed: illegal option -- -" >&2
exit 1
EOF
chmod +x "$gnu/sed" "$bsd/sed"

for flavour in gnu bsd; do
  cat >"$temporary_root/$flavour-env.sh" <<EOF
export PATH="$temporary_root/$flavour:\$PATH"
EOF
done

failures=0

expect() {
  local label="$1" expected="$2" actual="$3"

  if [[ "$actual" == "$expected" ]]; then
    return
  fi

  printf 'FAIL %s:\n  expected %s\n  got      %s\n' "$label" "$expected" "$actual" >&2
  failures=$((failures + 1))
}

run() {
  local sed_directory="$1" command="$2"
  shift 2

  jq -n --arg command "$command" --arg cwd "$temporary_root" \
    '{session_id: "session", cwd: $cwd, tool_input: {command: $command, description: "Edit", timeout: 5000}}' \
    | PATH="$sed_directory:$system_path" sh "$hook" "$@"
}

rewritten() {
  run "$@" | jq -r '.hookSpecificOutput.updatedInput.command'
}

expect 'an empty suffix is dropped for GNU sed' "sed -i 's/a/b/' f.txt" "$(rewritten "$gnu" "sed -i '' 's/a/b/' f.txt")"
expect 'a double-quoted empty suffix is dropped' "sed -i 's/a/b/' f.txt" "$(rewritten "$gnu" "sed -i \"\" 's/a/b/' f.txt")"
expect 'the BSD -I flag becomes -i' "sed -i 's/a/b/' f.txt" "$(rewritten "$gnu" "sed -I '' 's/a/b/' f.txt")"
expect 'a combined flag keeps its other letters' "sed -Ei 's/a+/b/' f.txt" "$(rewritten "$gnu" "sed -Ei '' 's/a+/b/' f.txt")"
expect 'an attached suffix is left alone' '' "$(run "$gnu" "sed -i.bak 's/a/b/' f.txt")"
expect 'an empty script after -e is left alone' '' "$(run "$gnu" "sed -e '' -i f.txt")"
expect 'BSD sed keeps its empty suffix' '' "$(run "$bsd" "sed -i '' 's/a/b/' f.txt")"
expect 'quoted text in another command is left alone' '' "$(run "$gnu" "echo \"sed -i '' s/a/b/ f.txt\"")"
expect 'every sed in a list and pipeline is rewritten' \
  "sed -i 's/a/b/' a.txt && grep -c b a.txt | sed -i 's/c/d/' b.txt; sed -n p c.txt" \
  "$(rewritten "$gnu" "sed -i '' 's/a/b/' a.txt && grep -c b a.txt | sed -i '' 's/c/d/' b.txt; sed -n p c.txt")"
expect 'sed run by find -exec is rewritten' "find . -name '*.txt' -exec sed -i 's/a/b/' {} +" \
  "$(rewritten "$gnu" "find . -name '*.txt' -exec sed -i '' 's/a/b/' {} +")"
expect 'sed run by xargs is rewritten' "git ls-files | xargs sed -i 's/a/b/'" \
  "$(rewritten "$gnu" "git ls-files | xargs sed -i '' 's/a/b/'")"
expect 'sed run by xargs -I is rewritten' "xargs -I {} sed -i 's/a/b/' {}" \
  "$(rewritten "$gnu" "xargs -I {} sed -i '' 's/a/b/' {}")"
expect 'an explicit BSD sed path is left alone' '' "$(run "$gnu" "$bsd/sed -i '' 's/a/b/' f.txt")"
expect 'a heredoc after sed survives the rewrite' "$(printf "sed -i 's/a/b/' f.txt && cat <<EOF\nx ''\nEOF")" \
  "$(rewritten "$gnu" "$(printf "sed -i '' 's/a/b/' f.txt && cat <<EOF\nx ''\nEOF")")"
expect 'sed after a heredoc is denied with the fix' 'deny' \
  "$(run "$gnu" "$(printf "cat <<EOF >f.txt\na\nEOF\nsed -i '' 's/a/b/' f.txt")" | jq -r '.hookSpecificOutput.permissionDecision')"
expect 'the other tool input fields are kept' 'Edit 5000' \
  "$(run "$gnu" "sed -i '' 's/a/b/' f.txt" | jq -r '.hookSpecificOutput.updatedInput | "\(.description) \(.timeout)"')"
expect 'Codex is denied with the corrected command' "deny sed -i 's/a/b/' f.txt" \
  "$(run "$gnu" "sed -i '' 's/a/b/' f.txt" codex | jq -r '.hookSpecificOutput | "\(.permissionDecision) \(.permissionDecisionReason | split(": ") | last)"')"
expect 'GNU sed from CLAUDE_ENV_FILE is found' "sed -i 's/a/b/' f.txt" \
  "$(CLAUDE_ENV_FILE="$temporary_root/gnu-env.sh" rewritten "$bsd" "sed -i '' 's/a/b/' f.txt")"
expect 'BSD sed from CLAUDE_ENV_FILE is found' '' \
  "$(CLAUDE_ENV_FILE="$temporary_root/bsd-env.sh" run "$gnu" "sed -i '' 's/a/b/' f.txt")"

cp "$temporary_root/gnu-env.sh" "$session_env/sessionstart-hook-0.sh"
expect 'GNU sed from a session start hook is found' "sed -i 's/a/b/' f.txt" \
  "$(rewritten "$bsd" "sed -i '' 's/a/b/' f.txt")"

if ((failures > 0)); then
  exit 1
fi

printf 'portable-sed tests passed\n'
