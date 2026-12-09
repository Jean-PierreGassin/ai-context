#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-block-sed-in-place-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/block-sed-in-place.sh"
export XDG_STATE_HOME="$temporary_root/state"
readonly python_stub="$temporary_root/python-stub"
export XDG_STATE_HOME="$temporary_root/state"

mkdir -p "$python_stub"
cat >"$python_stub/python3" <<'EOF'
#!/bin/sh
echo python-started
EOF
chmod +x "$python_stub/python3"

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
  jq -n --arg command "$1" \
    '{session_id: "session", transcript_path: "/home/-Users-jp-repos-Tixi/session.jsonl", cwd: "/tmp", tool_input: {command: $command}}' \
    | sh "$hook" "${@:2}"
}

decision() {
  run "$@" | jq -r '.hookSpecificOutput | "\(.permissionDecision): \(.permissionDecisionReason)"'
}

denied() {
  expect "$1 is denied" "deny: Change files with Edit or Write, not \`sed -i\`." "$(decision "$1")"
}

allowed() {
  expect "$1 is allowed" '' "$(run "$1")"
}

skipped() {
  expect "$1 never starts Python" '' "$(PATH="$python_stub:$PATH" run "$1")"
}

denied "sed -i 's/a/b/' f.txt"
denied "sed -i '' 's/a/b/' f.txt"
denied "sed -i \"\" 's/a/b/' f.txt"
denied "sed -i.bak 's/a/b/' f.txt"
denied "sed -I '' 's/a/b/' f.txt"
denied "sed -Ei 's/a+/b/' f.txt"
denied "sed -ni 's/a/b/p' f.txt"
denied "sed --in-place 's/a/b/' f.txt"
denied "sed --in-place=.bak 's/a/b/' f.txt"
denied "sed -e 's/a/b/' -i f.txt"
denied "/usr/bin/sed -i 's/a/b/' f.txt"
denied "git ls-files | xargs sed -i 's/a/b/'"
denied "git ls-files | xargs -I {} sed -i 's/a/b/' {}"
denied "find . -name '*.txt' -exec sed -i 's/a/b/' {} +"
denied "sudo -u builder sed -i 's/a/b/' f.txt"
denied "env -u LANG sed -i 's/a/b/' f.txt"
denied "grep -c a f.txt && sed -i 's/a/b/' f.txt"
denied "$(printf "cat f.txt\nsed -i 's/a/b/' f.txt")"
denied "$(printf "sed \\\\\n  -i 's/a/b/' f.txt")"
denied "$(printf "sed\t-i 's/a/b/' f.txt")"
denied "sed -i 's/a/b/' f.txt" codex
denied "sh -c \"sed -i '' 's/a/b/' f.txt\""
denied "bash --norc -c \"sed -i 's/a/b/' f.txt\""
denied "bash -o pipefail -c \"sed -i 's/a/b/' f.txt\""
denied "bash -euo pipefail -c \"sed -i 's/a/b/' f.txt\""
denied "bash -lc 'grep -c a f.txt && sed -i s/a/b/ f.txt'"

allowed "sed -n '1,5p' f.txt"
allowed "sed 's/a/b/' f.txt > g.txt"
allowed "sed -e 's/-i/x/' f.txt"
allowed "sed -f -i f.txt"
allowed "grep -i x f.txt | sed 's/a/b/'"
allowed "echo \"sed -i 's/a/b/' f.txt\""
allowed "git commit -m 'sed -i is denied'"
allowed "find . -name '*.txt' -exec grep -i a {} +"
allowed "sh -c \"sed -n '1,5p' f.txt\""
allowed "bash script.sh \"sed -i 's/a/b/' f.txt\""

skipped 'git status'
skipped "sed -n '1,5p' f.txt"
skipped 'grep -i x f.txt'
skipped 'ls ~/.sed-cache/item'

if ((failures > 0)); then
  exit 1
fi

printf 'block-sed-in-place tests passed\n'
