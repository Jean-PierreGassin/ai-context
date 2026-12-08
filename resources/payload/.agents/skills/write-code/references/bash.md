# Bash

- Target the oldest Bash the project supports (3.2 when macOS Bash is in scope). `#!/usr/bin/env bash` unless the repo pins a path. Run ShellCheck.
- `set -euo pipefail`, and check expected failures explicitly with `if !`.
- Declare `local`, `readonly`, and `export` separately from `$(...)`.
- Brace expansions (`"${value}"`) and test with `[[ ]]`. NUL-delimit filenames.
- `snake_case` functions and variables, `ALL_CAPS` constants and exports. Option variables match the option (`force`).
- Parse options in one `while`/`case` loop inside `main`, and end with `main "$@"`.
