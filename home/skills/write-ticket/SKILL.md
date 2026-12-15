---
name: write-ticket
description: Write or edit tracker tickets. Use when drafting a story, bug, task or investigation.
---

- Look for an existing ticket first, and never invent a key.
- Copy fields (parent, type, priority, labels, links) from recent siblings, then read the ticket back. If work starts now, make sure it shows on the board and not only in the backlog.
- Write outcomes, business rules, edge cases and test scenarios in domain terms. Leave code, file, column and step-by-step detail to the plan, the title included.
- Make it stand alone, with every reference named and linked. Point to tickets, decisions or roles, never to colleagues by name.
- Everyday words, short sentences. State facts as facts and doubts as doubts.

Each type has its panels, in this order, with the panel type in brackets. Use the tracker's panels where it has them, and headings with the same names elsewhere.

- **Story**, `[Area] - [Capability]`:
  - **User Story** (note): "As a [role], I would like [capability], so that [benefit]", from the end user's view even for backend work.
  - **Background** (info): why, the decisions that shape it, and dependencies.
  - **Acceptance Criteria** (success): what anyone can check without code, with edge cases and non-goals. One story per distinct user value, with tasks linked as implementing it.
- **Task**, `[Area] - [Slice]`:
  - **Description** (info): one or two technical sentences, linking the parent story.
  - **Background** (note): the need or limit behind the approach.
  - **Task** (success): one bullet per area of behaviour, with specifics as sub-bullets, then tests as scenarios.
- **Bug**, `[Area] - [Observable symptom]`:
  - **Bug Report** (warning): the symptom in one sentence without a diagnosis, the fewest numbered steps, expected and actual.
  - **Root Cause** (info): what causes it, linking the report it came from.
  - **Fix** (success): what must be true afterwards, and the boundary to test.
- **Investigation**, `Investigate [subject]`:
  - **Question** (note): one question that fits the time box.
  - **Background** (info): what triggered it, and what is known or ruled out.
  - **Approach & Definition of Done** (success): what to inspect, and the decision, recommendation or follow-up ticket that ends it. Link it as blocking the ticket that needs the answer.
