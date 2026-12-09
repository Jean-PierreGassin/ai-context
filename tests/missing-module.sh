#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-missing-module-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/missing-module.sh"
readonly with_uv="$temporary_root/with-uv"
readonly without_uv="$temporary_root/without-uv"
export XDG_STATE_HOME="$temporary_root/state"

mkdir -p "$with_uv" "$without_uv"
printf '#!/bin/sh\nexit 0\n' >"$with_uv/uv"
chmod +x "$with_uv/uv"

for tool in python3 cat dirname sh; do
  ln -s "$(command -v "$tool")" "$with_uv/$tool"
  ln -s "$(command -v "$tool")" "$without_uv/$tool"
done

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

reject() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    printf 'FAIL %s: got %s\n' "$label" "$output" >&2
    failures=$((failures + 1))
  fi
}

failure() {
  local command="$1" module="$2" path="${3:-$with_uv}"
  local error="Exit code 1
Traceback (most recent call last):
  File \"<stdin>\", line 1, in <module>
ModuleNotFoundError: No module named '$module'"

  jq -nc --arg command "$command" --arg error "$error" \
    '{session_id: "test", cwd: "/", hook_event_name: "PostToolUseFailure", tool_name: "Bash", tool_input: {command: $command}, error: $error, is_interrupt: false}' \
    | PATH="$path" "$path/sh" "$hook"
}

expect 'a missing yaml names its package and uv' \
  '"hookEventName": "PostToolUseFailure".*uv run --with pyyaml python' "$(failure 'python3 -I script.py' yaml)"
expect 'a missing PIL submodule names pillow' 'uv run --with pillow python' "$(failure 'cd shots && python3 - <<EOF
from PIL import Image
EOF' PIL.Image)"
expect 'the advice warns off the shared interpreter' "uv run --with opencv-python python.*Don't pip install into the shared interpreter" "$(failure 'python3 -c "import cv2"' cv2)"
expect 'an unmapped module is offered as a same-name package' 'uv run --with openpyxl python \.\.\.` if openpyxl is the package' "$(failure 'python3 report.py' openpyxl)"
expect 'without uv a throwaway environment is suggested' 'python3 -m venv.*pyyaml' "$(failure 'python3 script.py' yaml "$without_uv")"
reject 'without uv the advice does not mention uv' 'uv run' "$(failure 'python3 script.py' yaml "$without_uv")"
expect 'a module missing inside a container is silent' '^$' "$(failure 'docker exec api python -c "import evaluate"' evaluate)"
expect 'a module missing under pytest is silent' '^$' "$(failure 'pytest tests' app)"
expect 'a module missing under python -m pytest is silent' '^$' "$(failure 'python3 -m pytest tests' app)"
expect 'a module missing under python -m unittest is silent' '^$' "$(failure 'python -B -m unittest discover' app)"
expect 'a script run beside a test runner is silent' '^$' "$(failure 'python3 setup.py && python3 -m pytest' app)"
expect 'another failure is silent' '^$' "$(
  jq -nc '{hook_event_name: "PostToolUseFailure", tool_name: "Bash", tool_input: {command: "python3 x.py"}, error: "Exit code 2\nSyntaxError: invalid syntax", is_interrupt: false}' \
    | PATH="$with_uv" "$with_uv/sh" "$hook"
)"

if ((failures > 0)); then
  exit 1
fi

printf 'missing-module tests passed\n'
