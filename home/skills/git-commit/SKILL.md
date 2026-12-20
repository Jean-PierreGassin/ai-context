---
name: git-commit
description: Stage, split and commit changes, and manage Git history. Use when committing, writing commit messages or rewriting history.
---

- Split by purpose. Mechanical edits that keep behaviour come first in a commit that says so, then the behaviour change. Keep one fix whole.
- Before the first push, fold a fix into the commit it corrects. After it, add a new commit.
- Message: the format the repository enforces. Otherwise `KEY - What the change accomplishes` with the branch's key if it has one, a blank line, and one bullet per change without a full stop.
- Never skip hooks. A commit runs the configured formatters, linters and style rules on what it changes: fix what they report, and never reformat old lines or fix findings it didn't cause. `python3 ~/.agents/tools/style.py` lists the style findings of the whole branch.
- Fix every style finding this change caused. No one waives one. When a rule looks wrong, tell the user, who changes it in ai-context.
- Never push to main or master. Every change goes through a pull request. Amp-hosted skill and plugin repositories are the exception: they publish by pushing to main.
