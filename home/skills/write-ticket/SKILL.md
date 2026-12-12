---
name: write-ticket
description: Write or edit tracker tickets. Use when drafting a story, bug, task or investigation.
---

- Use whichever tracker is signed in. Look for an existing ticket first, and never invent a key.
- Copy fields (parent, type, priority, labels, links) from recent siblings, then read the ticket back. If work starts now, make sure it shows on the board and not only in the backlog.
- Write outcomes, business rules, edge cases and test scenarios in domain terms. Leave code, file, column and step-by-step detail to the plan, the title included.
- Make it stand alone, with every reference named and linked. Point to tickets, decisions or roles, never to colleagues by name.
- Everyday words, short sentences. State facts as facts and doubts as doubts.

Sections by type, as panels where the tracker has them:

- **Story**, `[Area] - [Capability]`: "As a [role], I would like [capability], so that [benefit]" from the end user's view. Background. Acceptance criteria anyone can check without code, with edge cases and non-goals. One story per distinct user value, with tasks linked as implementing it.
- **Task**, `[Area] - [Slice]`: one or two technical sentences and the parent story. Background: the need or limit behind the approach. Task: one bullet per area of behaviour, then tests as scenarios.
- **Bug**, `[Area] - [Observable symptom]`: the symptom in one sentence without a diagnosis, the fewest steps, expected and actual. Root cause, with the report it came from. Fix: what must be true afterwards and the boundary to test.
- **Investigation**, `Investigate [subject]`: one question that fits the time box, what is known or ruled out, what to inspect, and the decision that ends it. Link it as blocking the ticket that needs the answer.
