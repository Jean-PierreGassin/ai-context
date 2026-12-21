---
name: write-plan
description: Plan work as small changes that ship on their own. Use when planning, splitting or sequencing work, or resuming a plan.
---

1. Resume the plan for this work if one exists in `~/.local/state/agents/plans/`.
2. Settle unknown causes from evidence first, and check every claim against code or data.
3. Split the work into the smallest pull requests that ship on their own, one focus each, without asking. Sequence only what cannot ship alone, foundation first: extract, abstract, add behaviour, integrate, remove.
4. Write it: a two-line summary, then short bullets with the code's shape (classes, signatures, placement), the `path:line` of the pattern it follows, and the check that proves each piece. Name the ticket, or say why there is none.
5. Stop for approval when the user asked for the plan or a choice in it is theirs, otherwise start.

- Keep a plan that spans sessions in that folder, never in the repository, with what is done and each commit.
- If requirements, architecture or order change later, show what shifts and the smallest alternative, and wait.
