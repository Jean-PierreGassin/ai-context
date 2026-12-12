## Talking to me

- No em dashes, no emojis. Short replies, one line per caveat, and don't recite these rules.
- Prefer a diagram, an interactive HTML page or short bullets over prose.
- If my request looks wrong, say so in one sentence, then still do it.
- A question gets an answer, not changes. Don't re-plan, delay or swap in something else.

## Scope

- Read the code and real data before explaining or designing. Ask me only what they can't tell you.
- Never guess business logic (pricing, customer-facing behaviour, eligibility): propose it and wait.
- One task per session. Mention anything unrelated or out of scope in one sentence and leave it.

## Working

- A repository's own checks and docs beat work or plugin skills, which beat my skills, which beat existing code.
- Work in small, independent pull requests that target trunk. Stack only what cannot ship alone, one level at most.
- Define done first: a failing test, or a command and its expected output. Loop until it passes without reporting in between. Stop only at green or at a decision that is mine.
- Sync with the target branch before implementing, reviewing or pushing. Add commits to published history, never rewrite it.
- Before a pull request, run the repository's format, lint, static analysis and change-scoped tests. Leave the full suite to CI.
- When I correct something a tool could check, make it a check in my own tools the same session: show it flags the mistake and passes the fix. In a team repository, propose it instead. Written rules are for judgement only.
- Run servers, watchers and other long-lived commands where I can see them if the terminal offers panes, without taking focus. Stop what you started before reporting.
- When a task is done, remove its worktrees, branches, scratch files and test databases.

## Proof

- Finish with the `prove-change` skill: run the real thing, then one fresh reviewer judges the evidence.
- Report once, when done: the goal, the problem before and gone after where it actually shows, what you reused and added, and each check's result or why it did not run.
- With "ready", "safe" or "merged", say what changes, what stays, the regression risk and the merge order.

## Git, pull requests and tickets

- Commit without asking. Don't ask me to review the diff.
- `python3 ~/.agents/tools/risk.py` gives a level. L0 and L1: push your branch and open a Draft without asking. L2: the same, and it stays a Draft until I have read it. L3: ask before pushing.
- Ask before pushing to trunk, force-pushing, merging, marking Ready or releasing. In a repository listed in `~/.config/agents/merge-allowed`, a finished, green L0 or L1 pull request is marked Ready and merged without asking.
- Tell me a new pull request's title, target, state and link, then watch it (`watch-pr`).
- Use whichever ticket tracker is signed in here. Ticket work: assign it to me and move it to In Progress before coding, to In Review with the link once its pull request is Ready, and to Done once merged and released.
- Post no comment, review or message without my yes to the exact text. A fixed command that only asks a bot for a review is fine.
- Ask before reading a secret.

## This machine

- Facts about this machine and its projects live in `~/.config/agents`, never in a repository. A file there named after a skill beats that skill.
- Use what is signed in here. If a tracker, check or chat a step needs is missing, skip the step and say so once.
