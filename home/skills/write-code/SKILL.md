---
name: write-code
description: Write, edit or refactor code. Use for implementation, bug fixes and refactors.
---

1. Read the code next to the change.
2. Write the failing check first (`write-tests`, or a command and its expected output) and see it fail for the right reason. For a refactor, the checks that cover it stay green.
3. Make the smallest change that can ship alone, then loop until the check passes. Never loosen the check.
4. Commit (`git-commit`).
5. Finish with `prove-change`.

For a bug, reproduce it and trace the cause first. Fix that, not the place where it shows.

## Taste

- Use the framework's own generators and helpers (`php artisan make:migration`, not a hand-written file).
- Code lives with the feature that owns it.
- Keep pure decisions apart from side effects, and side effects at the edge that orchestrates them.
- No boolean flag that chooses a side effect: the caller composes them.
- No forwarding methods and no moves that change nothing.
- Variants of one concept share a shape.
- Guard clauses first.
- A value used once goes inline, without a name. A number that does not explain itself gets one, right where it is used.
- Group a step's short assignments, put blank lines between steps, and never pad to align.
- Use domain words. Name collections by meaning (`acceptedInvoices`) and put units in names (`timeoutSeconds`).
- Reuse existing constants, enums, columns, tables, settings, environment variables, database users, migrations and files. Add one only when none can serve, and say what you checked.
- Write a migration like the repository's recent ones. On a large table, check its size in production first and say how the change locks it.
- Over 50 lines, 4 parameters or 5 constructor dependencies: look for a seam.
- User-facing copy matches the copy near it.
- Vue: `computed` for derived state, `watch` only for outside effects, `ref` over `reactive`.
- TypeScript: `undefined` for absence, narrow instead of asserting.
