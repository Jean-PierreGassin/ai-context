---
name: parallel-work
description: Create, use and remove Git worktrees, and hand work to other agents, here or in the cloud. Use when work needs its own checkout, when several pieces run at once, or when a lot of reading could be split up.
---

- Work in the main checkout unless it must stay free or pieces run in parallel.
- Create a worktree with the project's own command if it has one, otherwise `git worktree add` from the target branch. Copy the ignored files it needs unprinted, and install dependencies.
- If the branch already has a worktree, use that one. Check its branch and state before editing.
- Remove one with `python3 ~/.agents/tools/remove_worktree.py <path>`. It refuses while work is uncommitted or unpushed.

## When to send out helpers

- You may start helper agents without asking for reading that splits into independent parts: research, exploring code, going through logs or test output. Start them together, three at most, each returning a short summary with its sources.
- Pick the model and effort for each job: the cheapest model at low effort for searching and listing, a middle one for reading and summarising, your own only for judgement. Every helper spends the user's usage.
- Do it yourself when it takes a few steps, when the next step depends on the last, or when explaining it costs more than doing it.
- Keep writing in one agent, unless the parts share no files or decisions and each has its own check.
- Archive each helper's thread or subagent once its work is over, whether it read or wrote. Before you report, stop any still running that the task no longer needs.

## Handing work over

- One agent per worktree, no two on the same files, two at a time.
- Brief it so it can start cold: the goal and why, what to read, what is already known, decisions made, the check that proves it done, and what it must not touch.
- It commits but does not push (in the cloud it pushes its own branch), starts no agents of its own, and ends with done, blocked or failed plus its check.
- Run its check yourself before trusting its report. An agent's report is never the user's approval.
- Answer its questions from the code. Pass on only the user's decisions, with a recommendation.

## Work that runs in the cloud

- The whole task runs there. Your command line only starts it, sends follow-ups and reads the result.
- Push first, because it starts from the remote. It may have only the repository's own instructions and not these rules, so put the goal, the limits and the check in the brief.
- Give each session one task that ends in a branch. Fetch that branch and run `prove-change` on it here before it goes further.
