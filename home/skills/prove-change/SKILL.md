---
name: prove-change
description: Prove a finished change works by running the real thing, then have fresh subagents look for bugs and reproduce them. Use before reporting work done, opening a pull request or claiming a fix works.
---

## 1. Read the recipe

`python3 ~/.agents/tools/recipe.py` prints how to run and check this project, and where that file lives.

No recipe yet? Find out how the project runs, do it once, and write down only what worked:

- Start: the command, the address, how to sign in (where the secret lives, never the secret).
- Check: the commands and real inputs that show the main behaviour.
- `Visual files:` and `Data files:` followed by globs, for changes that need pictures or an old and new comparison.
- `Rule files:` followed by globs, for other texts that hold rules. When a line of a test, an `AGENTS.md`, a `SKILL.md` or one of these goes or changes, `goal.md` gives the reason: `<file>: <reason>`.

Change a recipe only when one of its steps steered you wrong. Never drop a check to get a change through.

## 2. Gather evidence

Commit first, then use an empty folder outside the repository:

- `goal.md`: the user's request in their own words, what counts as done, and anything they approved. Promise only what they asked for, and don't rewrite it between rounds to fit the result.
- `run.txt`: what you ran on the real thing. Only `python3 ~/.agents/tools/record.py <evidence folder> -- <command>` writes it. For a bug, the problem before and gone after. Your own remarks go in `notes.txt`.
- Something visible: `result.png`, and `target.png` or `target.md` with what was agreed. Look at both yourself, zoomed in, and fix what differs first.
- Existing data or results that change: `input.txt` says which real input was used, `old/` and `new/` hold the output before and after. Put each line of the difference you can explain in `approved.txt`, exactly as printed.
- A claim about production, such as its schema, size, settings or behaviour: check it read-only, and put the query and its answer in `notes.txt`. Never assume it.

Add `-2`, `-3` to the picture names for more than one.

Then try to break the change, and record that too. Where they apply: run it twice, interrupt it halfway, run two at once, start it from another folder, leave out an input.

## 3. Run the review

`python3 ~/.agents/tools/final_check.py <evidence folder>`

- For a stacked branch, add `. <the branch it stacks on>`, here and to `risk.py`, and `--base` to `prove_tests.py`.
- It starts no agents. Once the evidence is complete it writes briefs to `<evidence folder>/review/` and lists them. You run them as fresh subagents, each given only `Read <brief> and do what it says.`, never your own view of the change.
- The first round looks at everything: one subagent per `## ` angle of `review_find.md`, all at once, looks for problems. Then one more tries to reproduce each, unless they found nothing. Only a confirmed problem that matters in real use fails the change.
- Wait for every subagent, then run the check again: it reads their answers and records the verdict for this commit. A new commit needs new briefs.
- On a fail, fix every `important` one in one go, with the same mistake elsewhere. Change nothing else: leave a `nit` unless it is one line.
- After a fix, record the tests again and what the fix touches. Keep the other entries in `run.txt`: each names its commit.
- The same kind of problem twice means the design is wrong: change it, such as a fixed list of what is allowed instead of guesses at what is not.
- Each later round has one brief, which checks only the fixes. Fix and check again until it passes, without asking. If a fix leaves the same problem open, the check stops: show the user what is open.
- Report the verdict and everything it lists as they are. `python3 ~/.agents/tools/records.py` shows how many rounds changes take.
