---
name: git-commit
description: Stage, split and commit changes and manage Git history. Use when committing, writing commit messages, or rewriting history.
---

`${XDG_CONFIG_HOME:-$HOME/.config}/agents/git-commit` beats this skill when it exists.

- Split by purpose: mechanical or behaviour-preserving edits land first in their own commit that says so, then the behaviour change. Don't split a coherent fix.
- Each commit reads as original code against new: no commit moves or rewrites lines an earlier commit on the branch added. Land a structural commit first instead.
- Follow a format the repo enforces (`.git/hooks/commit-msg` or documented guidance). Otherwise: `KEY - What the change accomplishes`, with the key from the branch and no key if there is none, a blank line, then one bullet per change without trailing periods.
- Never skip hooks. Run the project's format, lint, static analysis and change-scoped tests; stop on failure, otherwise commit without waiting for approval.
- Push after merging in the target's latest HEAD, as the user's instructions allow; without such instructions, push only with the user's approval. Pushing to trunk, force-pushing, merging and releasing always need it.
- Rewrite only local, unpublished commits. Once a PR has review activity or is published, add a follow-up commit, and merge each updated parent into its child in a stack.
- In a planned stack, commit one entry in the plan's order, record its commit in the plan, and stop before the next. Never commit plan files.
