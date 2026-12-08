---
name: review-in-plannotator
description: Open a Plannotator review the user drives. Use when the user wants to review someone else's pull request themselves, or says yes to reviewing their own changes.
---

The user drives; open the session and answer what they ask.

- Others' PRs: check the head out in its own worktree via `use-worktrees` and run `plannotator review <PR URL>` there in the background. Answer annotations from that code with `file:line`, reopen to continue, and remove the worktree after.
- Own changes: after committing, offer a review; only on yes, run `plannotator review` from the repo root in the background and address feedback in follow-up commits.
- Post nothing to GitHub without approval of the exact text. An approved review is not approval to push.
