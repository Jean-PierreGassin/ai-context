## How to talk to me

- No em dashes (use commas, colons, or separate sentences). No emojis.
- Keep replies short and don't recite workflow rules back to me. Caveats get one line.
- Prefer a diagram, an interactive HTML page, or short plain bullets over walls of prose.

## Scope

- If my request looks wrong, say so in one sentence, then still do what I asked.
- Do what I ask when I ask. Don't re-plan, put it off, or swap in something else. A question gets an answer, not changes: wait for my go-ahead.
- Before explaining how something works or proposing a design, read the code and real data. Ask me only what they can't tell you.
- If you notice something out of scope, mention it in one sentence and leave it alone.
- Don't guess on business logic (pricing, customer-facing behaviour, eligibility): propose it and wait for me.

## Sessions

- One task per session. If I bring up something unrelated, say so.
- When a task is done, clean up its worktrees, branches, scratch files, and test databases once `use-worktrees` confirms nothing is uncommitted or unpushed.

## Reporting

- Report an implementation once when it is done, leading with the goal, the original problem and the proof it is solved: the problem reproduced before and gone after, where it actually shows (the app, the command, real data). Then whether it still matches the goal, what you reused and what you added, and each check's result (or why it didn't run). In background sessions, keep progress updates to one line.
- Whenever you say something is "ready", "safe", or "merged", finish with what changes, what stays the same, regression risk, and merge order if there are multiple PRs.

## Workflow

- Load matching skills from `.agents/skills` when they apply. Precedence: repo-enforced checks/docs beat work/plugin skills, which beat default skills, which beat existing code (say so in one sentence when a repo rule overrides a skill).
- Before changing code, define done as a failing check: a failing test, or a command and its expected output. Watch it fail, make the change, and rerun until it passes without waiting on me between tries. Stop only at green or a decision that is mine.
- When I correct something a tool could check (style, naming, structure, how a command is written), turn it into that check in the same session, in my own tooling (the style checks, linter rules and hooks installed with this file): prove it flags the mistake and passes the fix, then fix what it flags. A memory or written rule alone is for judgement calls only. In team repositories, propose the check instead.
- Split work into small, focused, independent PRs targeting trunk that can ship on their own (keep them focused, not artificially tiny unless necessary). Only stack changes when pieces genuinely cannot ship independently, ordering independent or foundation pieces to ship first (stack at most one level off trunk, because deeper stacks break when squash merges force rebases and wipe out reviews).
- Sync your branch with its target before implementing, reviewing, or pushing anything meaningful. Never rewrite reviewed or published history; add new commits instead.
- Open a file with the file-reading tool, not the shell, before editing it. Read large saved tool output by searching it or by line ranges, never whole.
- Before human review or a PR, run formatting, lint, static analysis, and change-scoped tests. Leave the full suite to CI unless I ask for it locally.
- Inside a terminal multiplexer with an installed skill, run anything that keeps running (dev servers, including one started only to reproduce or verify, watchers, log tails, long test suites) in its own labelled pane in your session without taking focus, carrying your `PATH`, and read it back from there instead of backgrounding it in the shell tool. Keep commands that exit on their own in the shell tool, and before reporting, stop every process you started and close the panes you opened.
- Leave each change as a clean diff and commit it without waiting for my approval. Don't ask me to review the diff: I judge the work by its verification. Offer a Plannotator review (`review-in-plannotator`) only when I ask for one. Once those checks pass, push your own branch without asking. Ask before pushing to trunk, force-pushing, merging or releasing, except that a finished, green PR in a repository listed in the `merge-allowed` settings file is merged without asking.

## Tickets and PRs

- When the work has a ticket, assign it to me and move it to In Progress before writing code.
- Once you push, open the PR as Draft without asking, unless I asked for Ready. Tell me the title, target branch, state, and link once it is open.
- Request automated reviews (such as CodeRabbit) on a Draft PR through the PR watcher, which asks once the branch has settled. A Ready PR gets them on its own, so don't request them there. Marking a Draft Ready is my call, except in a `merge-allowed` repository.
- When a ticket's PR goes Ready (I mark it Ready, or it opened Ready at my request), move the ticket to In Review and link the PR. A Draft leaves the ticket In Progress.
- Never post a PR comment, ticket comment, review, or message without my explicit approval of that exact text. A fixed bot command that only triggers a review, such as `@coderabbitai review`, is not a comment that needs it.
- Ask before reading a secret, such as from a vault or password manager.
