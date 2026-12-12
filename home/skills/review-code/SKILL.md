---
name: review-code
description: Review someone else's pull request or branch against its goal and the project's standards. Use when asked to review one. Your own change is judged by prove-change instead.
---

1. Check the branch out in its own worktree. Install dependencies only to reproduce a finding, after reading the install scripts.
2. Read the goal (ticket, description), the diff, the threads already there, and the pull requests it stacks on.
3. Have one fresh, read-only agent review the diff from the goal and the standards alone, never from the author's reasoning.
4. Prove each finding yourself: trace it to what a user sees, or reproduce it. Take test and lint results from the pull request's own checks.
5. Report findings most severe first: `path:line`, what is wrong, how it fails, and the written rule or goal it breaks. List what you could not verify apart from them.

- Before raising something, check how the rest of its file does it, and whether a commit did it on purpose.
- Leave out what a person or bot already raised, problems the change did not cause, and taste.
- Ask about business behaviour instead of proposing it.
- Draft comments in the user's voice, taken from their own past reviews there. Post only the exact text they approve, and claim no work they did not do.
- On a second round, review only what changed since the first. Stop after two.
