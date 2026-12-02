---
name: handoff
description: Write a handoff prompt that lets the next session continue the current work cold, and start the fresh session that takes over and keeps working. Use when handing work to another session, agent or person, or when context passes ~350k tokens.
---

Write the handoff as a prompt to the next session: a senior engineer who knows the stack well but hasn't seen this conversation, and who acts on it at once. Address it to them in the imperative ("Read X. Run Y. Fix Z."). It is a working prompt, not a report or a session log.

First finish or stop any running subagents and background tasks, and carry their results or state into the note.

Run `python3 scripts/handoff-state.py` (in this skill's directory) to gather the verified location, branch, HEAD, working tree state, worktree locks, open PR, and exact output path. Link to plans, tickets, and reference files by exact path or URL instead of copying them in. Break the remaining work into independent pieces and mark where to start.

Start the note with a **Last session** section written for the user, not the next session. The user may have missed the previous session's final report, and the new session restates this section to them in its first reply. In short bullets, list what the session changed and its result: PRs opened or merged (with links), commits, files and installs changed, check results, decisions made, and anything the user still has to do. Include outcomes only, not how the session got there.

After that section, put in only what changes the next move:
- Goal and why, in one or two sentences
- Exact paths or links to read first, with a short note on what each holds
- Verified state on disk (from `scripts/handoff-state.py`, plus what's done and the last validation command and result)
- Decisions made and why
- Remaining work split into independent pieces, marking where to start, with a concrete pass/fail command and expected result for each (tell the receiver to loop on it until it passes)
- Constraints, gotchas, and dead ends

Leave out the history of the session, what was tried and abandoned (unless it is a trap to avoid), greetings, recaps and closing summaries. Write plain facts, flag anything unverified as a guess, and skip any section with nothing useful to say.

In continue mode, end the prompt with the instruction to keep going: work through the pieces in order without asking whether to continue, and stop only for a decision that is the user's or an approval the instructions require.

## Saving and finishing

Write the note once using the file-writing tool to the `Handoff path` printed by `scripts/handoff-state.py` (`${XDG_STATE_HOME:-$HOME/.local/state}/agents/handoff/{repository directory name}-{branch with / as -}-{UTC timestamp}-{first 8 characters of the session id}.md`, or `{task-slug}-...` outside a repo). Every handoff gets its own new file, so never write over an existing one or reuse another handoff's path. Keeping it outside every repo and worktree avoids worktree guards and lets any session read it.

Then finish based on the mode:

- **continue** (default, and at ~350k tokens): move this work to a fresh session (steps below).
- **paste** (the user wants text to paste, or a human is taking over): run `bash scripts/handoff-finish.sh copy <handoff path>` and reply in one line with the path and whether copying worked.
- **brief** (`dispatch-session` needs a subagent brief): reply with the file path.

### Moving to a fresh session

1. Make sure everything the handoff mentions is reachable from a new session in this directory: put scratch outputs and decisions in the handoff or under the handoff directory. Commit finished work first, and record anything still uncommitted or unpushed in state (pushes still wait for the user's approval).
2. Hand the worktree to the new session so removing this session won't delete it. Run `bash scripts/handoff-finish.sh lock <worktree path> "<new title>" "<this session's id>"` and record the worktree and its lock in the handoff.
3. Start the new session with `bash scripts/handoff-finish.sh start "<title>" <model> <absolute handoff path> "<this session's id>"`, on the same model, titled `<TICKET-KEY> - <Area> - <what it does>` (or `<Area> - <what it does>` with no ticket; never the repo name). With `claude`, this session's id is `$CLAUDE_CODE_SESSION_ID`. The script starts it in this directory in `auto` permission mode (`HANDOFF_PERMISSION_MODE` overrides), so it runs without permission prompts, waits until `claude agents` lists it, and fails if it doesn't appear or the title is taken.
4. Once the new session is listed, the script retires this session by itself after `HANDOFF_RETIRE_DELAY` seconds (default 20), with output in `<handoff path>.retire.log`. `retire` stops and removes the session (keeping the worktree it handed off, which `claude rm` would otherwise refuse to let go of), kills anything still running for it, exits non-zero if it couldn't, and says when the session must also be archived in the Claude app because it is linked to Remote Control. The new session's prompt tells it to confirm the State and run `retire` again as a check (it is safe to repeat), then keep working. Never stop or remove sessions by hand. Other harnesses need their own equivalent; if there isn't one, fall back to paste.
5. Reply in one line with the title the script printed and the handoff path, and stop there. Do no more work: this session is about to be removed.
