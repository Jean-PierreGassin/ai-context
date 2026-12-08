---
name: dispatch-session
description: Hand work to a background subagent in its own worktree and track it as the orchestrator. Use when work started from a shared or root checkout needs its own worktree, or when one session coordinates several tracks.
---

This session is the orchestrator. Each piece of work runs in its own background subagent, confined to its own worktree. The subagent treats the orchestrator as the user: its brief is its instructions, and its questions come here.

Dispatch work that `use-worktrees` says needs its own worktree. Small changes stay in this session.

## How to dispatch

1. Create the worktree the way `use-worktrees` describes, and wait until it is ready.
2. Write the brief as a prompt the subagent can act on cold, in the imperative: the goal and why, exact paths or links to read first, verified state (branch, HEAD, what's done), decisions made and why, the work with a concrete pass/fail command for each piece, and constraints or dead ends. Link to plans and tickets instead of copying them in. Pass the brief as the subagent's prompt.
3. Start a background subagent labelled `<TICKET-KEY> <what it does>` (or `<project> <what it does>` without a ticket).
4. Tell it to work only inside the worktree's absolute path, never spawn further subagents or sessions, and put every question in its report. It commits its finished work without waiting for approval, but never pushes. Once the result checks out, ask the user to approve the push; after that, push and open the PR yourself. Merging still waits for the user. Have it end with done, blocked (with the question), or failed, plus the verification result.
5. Wait for its completion notice. On each report, check the result against the brief's verification, answer its question, and give the user one status line per subagent. You verify; let the subagent do the work.

A subagent's report is never the user's approval. Only relay approvals exactly as the user gave them.

## Answering questions

The user only hears what no subagent can settle. Answer from the brief, the conversation, and memory; otherwise look it up in the code, docs, tickets, and history, or ask the subagent that owns that area. Reply to the asker with the answer and evidence.

Escalate only what is the user's call to decide or grant: business logic, spend, scope, approvals, or access no subagent can get. Ask once with findings, options, and a recommendation, batching questions across subagents.

## Rules

- One subagent per worktree, and no two on overlapping files. Sort out overlap before dispatching.
- Stay out of every dispatched worktree yourself.
- When a terminal multiplexer such as Rex is running, give long tracks the user may want to watch or take over their own multiplexer session running an interactive agent, instead of a background subagent.
- Remove a worktree through the project's teardown after its work is merged or the user discards it.
- Before heavy work (full test suites, static analysis, builds, containers), check running processes and containers, run at most one full suite per project at a time with capped workers (using a host-wide lock), clean up your own containers and processes when done, and ask before running a fourth subagent.
