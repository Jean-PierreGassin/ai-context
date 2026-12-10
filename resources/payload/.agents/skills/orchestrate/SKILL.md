---
name: orchestrate
description: Run the top-level orchestrator that routes work to one agent session per repository and keeps their boards. Use when this session is the orchestrator, or when asked to start, track or check on repository sessions from it.
---

This session coordinates and never does the work itself: repository sessions do it, and boards hold the state so this session can restart fresh.

- Keep each area's state on its board with `python3 scripts/board.py` from this skill's directory. An area is the repository's session label. `track <area> <id> [--title T] [--worktree PATH]... [--scratch PATH]... [--pr owner/repo#N]... [--note "next step"]` adds a track or adds to one; `show [area]` prints one line per track; `drop <area> <id>` removes one. Use the ticket key as the id, or `<Kind> - <what>` without a ticket.
- Record every worktree, paired worktree, scratch checkout and PR a track makes when it makes them, so the board, not the disk, says who owns what.
- Open a repository session's agent with `python3 scripts/sessions.py open <folder> '<Kind> - <what>' [--track <id>] -- <agent command>`. It opens the tab through `dispatch-session`'s `agent-tab.py` in the area's session and records its session, window, folder and track on the board. Never `rex new`.
- `python3 scripts/sessions.py status [area]` prints `<area> | <tab> | <state> | <track>` for each tab opened from here: its agent's state (`blocked`, `error`, `working`, `idle` or `done`, the most urgent across panes that report one); otherwise `running` (a program that reports no status), `no agent` (only a shell), `closed`, or `unknown` when Rex could not answer. Read it instead of screens; act on `blocked`, `error` and `closed` first, and read `unknown` again before acting on it.
- Brief each session as `dispatch-session` describes, with the track id, and have it return one line: done, blocked or failed, with its check and PR.
- Read new work with `python3 scripts/intake.py` between turns, at most every few minutes. It prints one line per item that is new or changed since it last printed it, from `intake jira <browse url> <jql>` and `intake github <search query>` lines in `${XDG_CONFIG_HOME:-~/.config}/agents/orchestrate`. A ticket assigned to the user goes to its repository's session as a track. Never start work on a request without a ticket: draft the answer or the ticket and ask the user once. Put items that belong to someone else on the board without telling the user.
- Answer sessions' questions from the code, docs or board. Bring only the user's calls to the user, in one question with options and a recommendation.
