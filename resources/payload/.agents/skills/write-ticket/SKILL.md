---
name: write-ticket
description: Write or edit tracker tickets. Use when drafting a story, bug, task or investigation, or deciding whether substantial work needs a ticket.
---

- Find the existing ticket from the project workflow and use its real key; never invent one.
- Follow the type's reference over older tickets: [story](references/story.md) (new user-facing capability), [bug](references/bug.md), [task](references/task.md) (one slice of a story), [investigation](references/investigation.md) (open question).
- Write outcomes, business rules, edge cases and test scenarios in domain terms, keeping constraints expensive to reverse. Leave out code, signatures and step order, saying they belong in a `write-plan` plan, and standard practice, saying review enforces it.
- No code identifiers in any section or the title, not even in inline code: no class, method, file, column or enum names. Describe the mechanism by what it does.
- Make it self-contained, with related tickets and every other reference named and linked. Point to tickets, decisions or roles, never colleagues by name.
- Write it plainly: everyday words, short sentences, facts stated flatly and doubts as doubts, no labels about the text itself.
- Copy tracker fields (parent, type, priority, assignee, labels, links) from recent siblings, then read the ticket back.
- A new ticket lands in its board's backlog. When its work starts now, run `python3 scripts/to-board.py <KEY>` from this skill's directory so it shows on the board; leave a ticket for later work in the backlog.
