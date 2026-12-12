---
name: prove-change
description: Prove a finished change works by running the real thing, then have one fresh reviewer judge the evidence. Use before reporting work done, opening a pull request or claiming a fix works.
---

## 1. Read the recipe

`python3 ~/.agents/tools/recipe.py` prints how to run and check this project, and where that file lives.

No recipe yet? Find out how the project runs, do it once, and write down only what worked:

- Start: the command, the address, how to sign in (where the secret lives, never the secret).
- Check: the commands and real inputs that show the main behaviour.
- `Visual files:` and `Data files:` followed by globs, for changes that need pictures or an old and new comparison.

Change a recipe only when one of its steps steered you wrong. Never drop a check to get a change through.

## 2. Gather evidence

Commit first, then use an empty folder outside the repository:

- `goal.md`: the user's request in their own words, what counts as done, and anything they approved.
- `run.txt`: the commands you ran on the real thing and their output. For a bug, the problem before and gone after.
- Something visible: `result.png`, and `target.png` or `target.md` with what was agreed. Look at both yourself, zoomed in, and fix what differs first.
- Data or calculations: `input.txt` says which real input was used, `old/` and `new/` hold the output before and after. Put each line of the difference you can explain in `approved.txt`, exactly as printed.

Add `-2`, `-3` to the picture names for more than one.

## 3. Ask the reviewer

`python3 ~/.agents/tools/final_check.py <evidence folder>`

- For a stacked branch, add `. <the branch it stacks on>`, here and to `risk.py`, and `--base` to `prove_tests.py`.
- It belongs to one commit, so a new commit needs a new run.
- On a fail, fix every instance of that kind of problem, not only the one named.
- After three failed rounds it stops: show the user the problems. Only if they say go on, run it once with `--after-person`.
- Report the verdict and anything it was unsure about as they are.
