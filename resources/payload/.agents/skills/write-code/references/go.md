# Go

Go naming beats `clean-code.md` naming.

- Keep initialisms (`ID`, `HTTP`). No `Get` on getters; predicates are `Valid` or `Empty`, not `IsValid`.
- Small interfaces in the consumer package; constructors return concrete types.
- Every goroutine has an owner that waits for it (`errgroup`) and the caller's context.
- Wrap with `%w` when callers need `errors.Is`/`errors.As`. Handle each error once.
- One blank line between an operation and its `if err != nil`, and before the next step.
- Error context names the failed operation, lowercase, no trailing punctuation (`"find customer: %w"`).
