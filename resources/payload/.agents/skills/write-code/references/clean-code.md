# Clean Code

- Put code with the feature that owns it (`invoice/retry-eligibility`), never in `utils`, `services`, `common`, or `helpers`.
- Keep pure decisions in their own unit and side effects at the orchestration boundary.
- No boolean flag choosing between side effects; let the caller compose them.
- Give variants of one concept (adapters, providers, sources) a shared shape and abstract base, even with one variant.
- No forwarding methods, and no extracting or moving code unchanged unless the piece owns a real responsibility.
- Guard clauses first, no `else` after an early exit. Name intermediate results instead of nesting calls.
- One blank line between phases and before every `if`, loop, `switch`, `match`, or `try`. Group short single-step assignments, property assignments separately. No alignment padding.
- Default limits, a cue to look for a seam: 40 lines, 4 parameters, 3 returns per function; 5 constructor dependencies; no nested control blocks besides exiting guards; one return type for new functions (a result object or enum, not nullable or union).
- Avoid `data`, `result`, `item`, `value`, `handler`, and `manager` when the domain has a better word.
- Booleans start with `is`, `has`, `can`, or `should`. Name collections by meaning (`acceptedInvoices`), not type. Put units in names (`timeoutSeconds`).
- Name literals with an existing constant or enum, a new enum for a closed set, else a local variable. Promote to a constant only when shared across methods, part of a long list, or a fixed variant identifier.
- User-facing copy matches nearby copy and what the code does, in everyday words.
