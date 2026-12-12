---
name: git-commit
description: Stage, split and commit changes, and manage Git history. Use when committing, writing commit messages or rewriting history.
---

- Split by purpose. Mechanical edits that keep behaviour come first in a commit that says so, then the behaviour change. Keep one fix whole.
- No commit moves or rewrites lines an earlier commit on the branch added.
- Message: the format the repository enforces. Otherwise `KEY - What the change accomplishes` with the branch's key if it has one, a blank line, and one bullet per change without a full stop.
- Never skip hooks. A commit runs the configured formatters, linters and style rules on the changed lines: fix what they report. `python3 ~/.agents/tools/style.py` lists the style findings of the whole branch.
- Keep a style finding only when the rule does not fit: add `<id> <reason>` to the file that `git rev-parse --git-path agents-kept` prints, and list it in the pull request.
- Update a branch by merging its target in.
- Never commit plans, recipes or evidence.
