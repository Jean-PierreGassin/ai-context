---
name: write-plan
description: Plan work as small, independent shippable changes (or a sequence when pieces genuinely depend on each other). Use when planning, splitting or sequencing multi-step work, or resuming a plan across sessions.
---

- Resume an existing plan if there is one ([persisted-plans](references/persisted-plans.md)).
- Prefer PRs that target trunk and ship alone; sequence only pieces that cannot, foundation first ([change-stack](references/change-stack.md)).
- Settle unknown causes from evidence first.
- Verify every claim against code or data; ask upfront only about the user's decisions (business logic, spend, scope).
- Show the code shape (classes, signatures, enums, placement) with file and line references to existing patterns. TL;DR first, then short bullets with evidence.
- Record the ticket or why there is none; choose where to work with `use-worktrees`.
- Persist plans that span sessions or form a stack. Stop for approval.
- Take changes to requirements, architecture or stack shape back to the user with what shifts and the smallest alternative, and wait for approval.
