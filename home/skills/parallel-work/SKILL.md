---
name: parallel-work
description: Create, use and remove Git worktrees, and hand work to other agents. Use when work needs its own checkout or when several pieces run at once.
---

- Work in the main checkout unless it must stay free or pieces run in parallel.
- Create a worktree with the project's own command if it has one, otherwise `git worktree add` from the target branch. Copy ignored local files it needs without printing them, and install dependencies.
- If the branch already has a worktree, use that one. Check its branch and state before editing.
- Remove one with `python3 ~/.agents/tools/remove_worktree.py <path>`. It refuses while work is uncommitted or unpushed.

## Handing work over

- One agent per worktree, no two on the same files, two at a time.
- Brief it so it can start cold: the goal and why, what to read, what is already known, decisions made, the check that proves it done, and what it must not touch.
- It commits but does not push, starts no agents of its own, and ends with done, blocked or failed plus its check.
- Run its check yourself before trusting its report. An agent's report is never the user's approval.
- Answer its questions from the code. Pass on only the user's decisions, as one question with a recommendation.
