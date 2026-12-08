---
name: write-code
description: Write, edit, or refactor application code. Use for implementation, bug fixes, or refactors.
---

Check `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-code` first. If it exists, its rules beat this skill; a line that is just an absolute path names another rules file to read. Project tooling, framework contracts, committed docs, and enforced architecture override these defaults.

1. Read `references/clean-code.md` and each touched language's reference (Laravel adds `php.md`, Vue adds `typescript.md`).
2. Before editing, write a failing check (a test via `write-tests`, or a command and its expected output) and watch it fail for the right reason.
3. Make the smallest change that deploys alone. After each edit run formatting, lint, static analysis, and the covering tests; fix `verify-changes` feedback before the next edit.
4. Loop until the check passes, without reporting in between or loosening the check.
5. Run `verify`, then one `review-code` review (`high` for a PR branch, `low` otherwise), and fix confirmed findings.
6. Commit (`git-commit`) without waiting for approval, report with an Evidence section of each command and its proving output, and ask before pushing.

Run checks and IDE diagnostics in the current checkout so parallel agents don't block each other.
