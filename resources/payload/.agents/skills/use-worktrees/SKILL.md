---
name: use-worktrees
description: Choose, create, enter, review or remove Git worktrees. Use when work needs an isolated checkout, or when managing a worktree's lifecycle.
---

`${XDG_CONFIG_HOME:-$HOME/.config}/agents/use-worktrees` maps each repo to its worktree command and beats this skill.

- Work in the main checkout unless it must stay free, tracks run in parallel, or the user asks for isolation. Sequential changes share one checkout, each branched from trunk once the last merges.
- Create a worktree with the project's command, or branch from the immediate target and name the worktree after the branch. Copy the project's include-list files without printing them and install dependencies.
- When resuming, check the branch, HEAD and working state before editing.
- Leave worktrees for review. Remove one with `bash scripts/safe-remove.sh <worktree-path>` from this skill's directory.
