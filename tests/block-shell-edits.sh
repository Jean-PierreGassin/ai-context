#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-block-shell-edits-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/block-shell-edits.sh"
readonly reason='deny: Change files with Edit or Write, not a heredoc or a script handed to an interpreter. Write a script file first when you need one.'
readonly project="/srv/project"
export XDG_STATE_HOME="$temporary_root/state"
readonly python_stub="$temporary_root/python-stub"

mkdir -p "$python_stub"
printf '#!/bin/sh\necho python-started\n' >"$python_stub/python3"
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
  jq -n --arg command "$1" --arg cwd "$project" '{session_id: "session", cwd: $cwd, tool_input: {command: $command}}' | sh "$hook"
}

decision() {
  run "$1" | jq -r '.hookSpecificOutput | "\(.permissionDecision): \(.permissionDecisionReason)"'
}

denied() {
  expect "$1 is denied" "$reason" "$(decision "$2")"
}

allowed() {
  expect "$1 is allowed" '' "$(run "$2")"
}

denied 'a Python heredoc that writes a file' $'python3 - <<\'EOF\'\nimport pathlib\npathlib.Path("app.py").write_text("x")\nEOF'
denied 'a Python heredoc read without a dash' $'python3 <<EOF\nopen("app.py", "w").write("x")\nEOF'
denied 'a Python one-liner that opens a file for writing' "python3 -c 'open(\"app.py\", \"a\").write(\"x\")'"
denied 'a Node one-liner that writes a file' "node -e 'require(\"fs\").writeFileSync(\"app.js\", \"x\")'"
denied 'a PHP one-liner that writes a file' "php -r 'file_put_contents(\"app.php\", \"x\");'"
denied 'a heredoc redirected into a project file' $'cat > src/app.py <<\'EOF\'\nprint(1)\nEOF'
denied 'a heredoc redirected after its marker' $'cat <<EOF >> /srv/project/notes.md\nmore\nEOF'
denied 'a heredoc through tee into a project file' $'tee src/app.py <<EOF\nprint(1)\nEOF'
denied 'a Perl in-place edit' "perl -pi -e 's/a/b/' src/app.py"
denied 'a write inside bash -c' "bash -c \"python3 -c 'open(\\\"a\\\", \\\"w\\\")'\""
denied 'a write after another command' $'git status && python3 - <<\'EOF\'\nopen("a", "w")\nEOF'

allowed 'a Python heredoc that only reads' $'python3 - <<\'EOF\'\nprint(open("app.py").read())\nEOF'
allowed 'a Python one-liner that only prints' "python3 -c 'print(1)'"
allowed 'a heredoc into a temporary folder' $'cat > /tmp/notes.txt <<EOF\nscratch\nEOF'
allowed 'a heredoc into the macOS temporary folder' $'cat > /private/var/folders/ab/T/notes.txt <<EOF\nscratch\nEOF'
allowed 'a heredoc used as a commit message' $'git commit -F - <<EOF\nFix rounding\nEOF'
allowed 'a heredoc inside a command substitution' $'gh pr create --body "$(cat <<\'EOF\'\nBody\nEOF\n)"'
allowed 'a heredoc printed to the terminal' $'cat <<EOF\nhello\nEOF'
allowed 'a Perl one-liner that only prints' "perl -ne 'print if /a/' src/app.py"
allowed 'a heredoc into a file named by a variable' $'cat > "$scratch/notes.txt" <<EOF\nscratch\nEOF'
allowed 'a Python script file' 'python3 scripts/build.py --write out.json'
expect 'a command without a heredoc or interpreter never starts Python' '' "$(jq -n '{cwd: "/srv/project", tool_input: {command: "git status"}}' | PATH="$python_stub:$PATH" sh "$hook")"

if ((failures > 0)); then
  exit 1
fi

printf 'block-shell-edits tests passed\n'
