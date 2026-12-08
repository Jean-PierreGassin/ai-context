---
name: write-code
description: Write, edit, or refactor application code. Use for implementation, bug fixes, or refactors.
---

Check `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-code` first. If it exists, its rules beat this skill; a line that is just an absolute path names another rules file to read. Project tooling, framework contracts, committed docs, and enforced architecture override these defaults.

1. Read the project's instructions, and the team's coding-standards docs when the project or workspace has them. The style hook enforces the house style: fix or justify every finding.
2. Before editing, write a failing check (a test via `write-tests`, or a command and its expected output) and watch it fail for the right reason.
3. Make the smallest change that deploys alone. After each edit run formatting, lint, static analysis, and the covering tests; fix `verify-changes` feedback before the next edit.
4. Loop until the check passes, without reporting in between or loosening the check.
5. Run `verify`, then one `review-code` review (`high` for a PR branch, `low` otherwise), and fix confirmed findings.
6. Commit (`git-commit`) without waiting for approval, report with an Evidence section of each command and its proving output, and ask before pushing.

Run checks and IDE diagnostics in the current checkout so parallel agents don't block each other.

## Taste

- Code lives with the feature that owns it.
- Pure decisions apart from side effects; side effects at the orchestration boundary.
- No boolean flag choosing side effects; the caller composes them.
- No forwarding methods or unchanged moves.
- Variants of one concept share a shape.
- Guard clauses first, no `else` after an early exit.
- Group a step's short assignments; blank lines go between phases. No alignment padding.
- Domain words in names, collections named by meaning (`acceptedInvoices`), units in names (`timeoutSeconds`).
- Reuse existing constants, enums, columns, tables and settings; a new one needs a reason none of them can serve. Name other literals with a local variable.
- Over 40 lines, 4 parameters, 3 returns or 5 constructor dependencies is a cue to look for a seam.
- User-facing copy matches nearby copy.
- Vue: `computed` for derived state, `watch` only for external side effects, `ref` over `reactive`.
- TypeScript: `undefined` for absence; narrow instead of asserting.
