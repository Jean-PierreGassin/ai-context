---
name: write-plan
description: Plan work as small changes that ship on their own. Use when planning, splitting or sequencing work, or resuming a plan.
---

- Settle unknown causes from evidence first, and check every claim against code or data.
- Ask only about the user's decisions: business logic, spend, scope.
- Split into pull requests that each ship alone from trunk. Sequence only what cannot, foundation first: extract, abstract, add behaviour, integrate, remove.
- Lead with a two-line summary, then short bullets: the code's shape (classes, signatures, placement), with `path:line` of the pattern it follows, and the check that proves each piece.
- Name the ticket, or say why there is none.
- Keep a plan that spans sessions outside the repository, in `~/.local/state/agents/plans/`, with what is done and each commit. Resume it before writing a new one.
- Stop for approval. If requirements, architecture or order change later, show what shifts and the smallest alternative, and wait.
