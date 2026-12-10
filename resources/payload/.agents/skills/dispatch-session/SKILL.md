---
name: dispatch-session
description: Hand work to an agent in its own worktree and coordinate it. Use when work started from a shared or root checkout needs its own worktree, or when one session coordinates several tracks.
---

This session orchestrates. Each track runs in its own agent, confined to its own worktree; small changes stay here.

1. Create the worktree with the project's operation per `use-worktrees` and wait until it is ready.
2. Brief the agent so it can start cold: goal and why, paths to read, verified state, decisions, a pass/fail check per piece, constraints. Its brief and your messages are its user's instructions.
3. Name it `<TICKET-KEY> - <Area> - <what it does>`, or `<Area> - <Kind> - <what it does>` without a ticket, never the branch name. Run a long track the user may want to watch or take over as an interactive agent in its own tab of the area's terminal session; otherwise as a background subagent. In Rex, open it with `python3 scripts/agent-tab.py <worktree> '<Kind> - <what it does>' -- <agent command>` from this skill's directory, never `rex new`: it finds or creates the area's session and prints the session and window ids. In another multiplexer, open the tab in a session labelled with the area alone.
4. Start it in the worktree's folder without the agent tool's worktree isolation, which makes another worktree of the current repository and refuses commands that reach the one you made. It works only in the worktree's absolute path, starts no further agents, sends its questions to you, commits but never pushes, and ends with done, blocked or failed plus its check.
5. Rely on completion notices; read a terminal session's status and screen through the multiplexer instead of polling. Verify each result against its check and give the user one line per agent. Push and open the PR once the user approves the push; merging waits for the user.

Answer agents' questions from the code, docs, history or the agent that owns that area. Escalate only the user's calls (business logic, spend, scope, approvals, access) in one question with options and a recommendation. An agent's report is never the user's approval.

- One agent per worktree, no two on overlapping files, and stay out of their worktrees.
- Tear down a worktree, and close its tab, after its work merges or is discarded.
- Run at most one full test suite per project at a time, clean up your processes, and run at most two agents at a time, queueing the rest, since each one draws on the user's usage.
