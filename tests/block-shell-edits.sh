#!/usr/bin/env bash
# shellcheck disable=SC2016 # fixtures hold literal $variables
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-block-shell-edits-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/block-shell-edits.sh"
readonly reason='deny: Change files in a repository with Edit or Write, not a heredoc or a script handed to an interpreter. Write a script file first when you need one.'
readonly project="$temporary_root/project"
readonly scratch="$temporary_root/scratch"
export XDG_STATE_HOME="$temporary_root/state"
readonly python_stub="$temporary_root/python-stub"

mkdir -p "$project/src" "$scratch" "$python_stub"
git -C "$project" init -q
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

never_starts_python() {
  expect "$1 never starts Python" '' "$(jq -n --arg command "$2" '{cwd: "/srv", tool_input: {command: $command}}' | PATH="$python_stub:$PATH" sh "$hook")"
}

denied 'a Python heredoc that writes a file' $'python3 - <<\'EOF\'\nimport pathlib\npathlib.Path("app.py").write_text("x")\nEOF'
denied 'a Python heredoc read without a dash' $'python3 <<EOF\nopen("app.py", "w").write("x")\nEOF'
denied 'a Python write through a named path' $'python3 - <<\'EOF\'\nimport pathlib\npath = pathlib.Path("src") / "app.py"\npath.write_text(path.read_text().replace("a", "b"))\nEOF'
denied 'a Python write opened over several lines' $'python3 - <<\'EOF\'\nwith open(\n    "app.py",\n    "w",\n) as file:\n    file.write("x")\nEOF'
denied 'a Python write through Path.open' "python3 -c 'import pathlib; pathlib.Path(\"app.py\").open(\"w\").write(\"x\")'"
denied 'a Python one-liner that opens a file for appending' "python3 -c 'open(\"app.py\", \"a\").write(\"x\")'"
denied 'a Python one-liner after a flag' "python3 -E -c 'open(\"app.py\", mode=\"w\")'"
denied 'a Python here-string' "python3 <<< 'open(\"app.py\", \"w\").write(\"x\")'"
denied 'Python code piped from echo' "echo 'open(\"app.py\", \"w\").write(\"x\")' | python3 -"
denied 'Python code piped from a heredoc' $'cat <<\'EOF\' | python3 -\nopen("app.py", "w").write("x")\nEOF'
denied 'a Node one-liner that writes a file' "node -e 'require(\"fs\").writeFileSync(\"app.js\", \"x\")'"
denied 'a Node one-liner after a preload' "node -r dotenv/config -e 'require(\"fs\").writeFileSync(\"app.js\", \"x\")'"
denied 'a PHP one-liner that writes a file' "php -r 'file_put_contents(\"app.php\", \"x\");'"
denied 'a Ruby one-liner that writes a file' "ruby -pe 'File.write(\"app.rb\", \"x\")'"
denied 'a Perl one-liner that opens a file for writing' "perl -le 'open(F, \">app.pl\")'"
denied 'a Perl three-argument open' "perl -e 'open my \$file, \">\", \"app.pl\"'"
denied 'a Perl in-place edit' "perl -pi -e 's/a/b/' src/app.py"
denied 'a Perl in-place edit with separate flags' "perl -p -i -e 's/a/b/' src/app.py"
denied 'a Perl in-place edit with a record separator' "perl -0pi -e 's/a/b/' src/app.py"
denied 'a Perl in-place edit over xargs' "git ls-files | xargs perl -pi -e 's/a/b/'"
denied 'a Perl in-place edit over command output' "perl -pi -e 's/a/b/' \$(git ls-files)"
denied 'a Perl in-place edit run by find' "find src -name '*.py' -exec perl -pi -e 's/a/b/' {} +"
denied 'a Node long eval option' "node --eval 'require(\"fs\").writeFileSync(\"app.js\", \"x\")'"
denied 'a Ruby in-place edit' "ruby -i -pe 'sub(/a/, \"b\")' src/app.rb"
denied 'a heredoc redirected into a project file' $'cat > src/app.py <<\'EOF\'\nprint(1)\nEOF'
denied 'a heredoc redirected after its marker' $'cat <<EOF >> '"$project"$'/notes.md\nmore\nEOF'
denied 'a heredoc through tee' $'tee src/app.py <<EOF\nprint(1)\nEOF'
denied 'a heredoc piped into tee' $'cat <<EOF | tee src/app.py\nprint(1)\nEOF'
denied 'a heredoc piped into sudo tee' $'cat <<EOF | sudo tee src/app.py\nprint(1)\nEOF'
denied 'a heredoc into a file named by a variable' $'target=src/app.py; cat > "$target" <<EOF\nprint(1)\nEOF'
denied 'a write inside bash -c' "bash -c \"python3 -c 'open(\\\"app.py\\\", \\\"w\\\")'\""
denied 'a heredoc inside bash -c' $'bash -c "python3 - <<\'EOF\'\nopen(\'app.py\', \'w\').write(\'1\')\nEOF"'
denied 'a write after another command' $'git status && python3 - <<\'EOF\'\nopen("app.py", "w")\nEOF'

allowed 'a Python heredoc that only reads' $'python3 - <<\'EOF\'\nprint(open("app.py").read())\nEOF'
allowed 'a Python read followed by a string argument' "python3 -c 'print(open(\"app.py\").read().count(\"a\"), \"words\")'"
allowed 'a Python write into a folder outside any repository' $'python3 - <<\'EOF\'\nimport json\njson.dump({}, open("'"$scratch"$'/out.json", "w"))\nEOF'
allowed 'a Python write to a path it cannot tell' $'python3 - <<\'EOF\'\nimport sys\nopen(sys.argv[0] + ".log", "w")\nEOF'
allowed 'a Python script file' 'python3 scripts/build.py --write out.json'
allowed 'a Python module' 'python3 -m json.tool app.json'
allowed 'a Python heredoc whose output is saved' $'python3 - > out.txt <<EOF\nprint(1)\nEOF'
allowed 'a Python one-liner that only prints' "python3 -c 'print(1)'"
allowed 'a PHP one-liner writing to standard error' "php -r 'fwrite(STDERR, \"x\");'"
allowed 'a PHP write to a standard stream' "php -r 'file_put_contents(\"php://stderr\", \"x\"); \$f = fopen(\"php://stdout\", \"w\");'"
allowed 'a Perl handle duplicated onto standard output' "perl -e 'open(STDERR, \">&STDOUT\"); open(my \$o, \">-\"); open(my \$e, \">&\", \"STDERR\"); print 1'"
allowed 'a Python name reused for a scratch write and a project read' $'python3 - <<\'EOF\'\nout = "'"$scratch"$'/a.txt"\nopen(out, "w").write("x")\nout = "app.py"\nprint(open(out).read())\nEOF'
allowed 'a heredoc into an unquoted command substitution' $'cat <<EOF > $(mktemp)\nscratch\nEOF'
allowed 'a Node script given heredoc data' $'node scripts/run.js <<EOF\n{"op": "writeFileSync(\\"app.js\\")"}\nEOF'
allowed 'a Perl script with an argument starting -i' 'perl scripts/run.pl -input data.txt'
allowed 'a Perl one-liner with arguments after --' "perl -e 'print 1' -- -install"
allowed 'a Perl include path' 'perl -Ilib scripts/run.pl'
allowed 'a Perl module import' "perl -Mstrict -we 'print 1'"
allowed 'a Perl one-liner that only prints' "perl -ne 'print if /a/' src/app.py"
allowed 'a heredoc into a folder outside any repository' $'cat > '"$scratch"$'/notes.txt <<EOF\nscratch\nEOF'
allowed 'a heredoc into /dev/null' $'cat > /dev/null <<EOF\nscratch\nEOF'
allowed 'a heredoc into a path it cannot tell' $'cat > "$unknown_folder/notes.txt" <<EOF\nscratch\nEOF'
allowed 'a heredoc after cd into a new temporary folder' $'cd "$(mktemp -d)" && cat > notes.txt <<EOF\nscratch\nEOF'
allowed 'a heredoc used as a commit message' $'git commit -F - <<EOF\nFix rounding\nEOF'
allowed 'a commit message heredoc with a logged error stream' $'git commit -F - 2>commit.log <<EOF\nFix rounding\nEOF'
allowed 'a heredoc inside a command substitution' $'gh pr create --body "$(cat <<\'EOF\'\nBody\nEOF\n)"'
allowed 'a body mentioning a write beside a reading interpreter' $'gh pr create --body "$(cat <<\'EOF\'\nUses writeFileSync("app.js") now\nEOF\n)" && python3 - <<\'EOF\'\nprint(1)\nEOF'
allowed 'a scratch script beside a reading interpreter' $'cat > '"$scratch"$'/a.py <<\'EOF\'\nopen("app.py", "w")\nEOF\npython3 - <<\'EOF\'\nprint(1)\nEOF'
allowed 'a heredoc printed to the terminal' $'cat <<EOF\nhello\nEOF'

never_starts_python 'a command without a heredoc or interpreter code' 'git status'
never_starts_python 'a PHP command without inline code' 'php artisan test --compact'
never_starts_python 'a Python script run' 'python3 scripts/build.py --write out.json'

if ((failures > 0)); then
  exit 1
fi

printf 'block-shell-edits tests passed\n'
