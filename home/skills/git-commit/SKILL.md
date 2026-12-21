---
name: git-commit
description: Stage, split and commit changes, and manage Git history. Use when committing, writing commit messages or rewriting history.
---

- Split by purpose. Mechanical edits that keep behaviour come first in a commit that says so, then the behaviour change. Keep one fix whole.
- Before the first push, fold a fix into the commit it corrects. After it, add a new commit.
- Message: the format the repository enforces. Otherwise `KEY - What the change accomplishes` with the branch's key if it has one, a blank line, and one bullet per change without a full stop.
- Never skip hooks. Fix every finding this change caused, and leave old lines and older findings alone. `python3 ~/.agents/tools/style.py` lists the style findings of the whole branch.
- When a rule looks wrong, tell the user, who changes it in ai-context. No one waives a finding.
