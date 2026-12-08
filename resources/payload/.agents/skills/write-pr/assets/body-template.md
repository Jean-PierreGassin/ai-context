Paste given context unchanged under `Description`. Drop the `Ticket` line without a ticket, keep `Reproduction` and the data line for bugs only, and `Rollback` only when `git revert` is not enough.

```text
Ticket: [ABC-123](https://tracker.example/browse/ABC-123)

**Description:**
[Why it exists, the state it leaves and what stays unchanged, in a sentence or two.]

**Reproduction:**
1. ...

**Changes:**
- [What behaves differently now, without identifiers or paths]

**Testing:**
Manually verified:
- We [ran it where, and checked which cases]
- [Whether affected data needs a fix, with steps, or can be retried]

**Review focus:** [Where to look; what is mechanical and what proves it.]

**Rollback:** [How to turn it off, and what that does and does not undo.]
```
