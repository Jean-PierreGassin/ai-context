---
name: watch-pr
description: Watch an open pull request for CI failures, conflicts and review feedback, and act on each with proof. Use right after opening a PR, Draft or Ready, after requesting a review, or when asked to keep an eye on one.
---

Keep the PR green, current and answered until it merges or closes, without waiting on the user.

- Watch with `gh pr checks --watch` or a background monitor, never tight polling, and give one status line per check.
- Reproduce CI failures locally and fix them. Resolve conflicts by merging the target in; never rebase or force-push published commits.
- Check each review comment against the code and prove whether it holds before changing anything.
- Commit fixes as follow-ups via `git-commit` and keep the body current via `write-pr`. Draft replies in the user's voice, without commit hashes, and post them only after the user approves the exact text.
- Request automated reviews as soon as the PR opens, Draft or Ready, and work their findings.
- After a merge, ask in your reply whether to release, naming the repository and short SHA, and only after the user says yes in chat run `python3 scripts/release.py <owner/repo> <merge-sha>` on its own from this skill's directory; never approve a CI hold any other way, including the browser.
- When it merges or closes, report what changed and stop.
