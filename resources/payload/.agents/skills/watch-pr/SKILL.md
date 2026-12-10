---
name: watch-pr
description: Watch an open pull request for CI failures, conflicts and review feedback, and act on each with proof. Use right after opening a PR, Draft or Ready, after requesting a review, or when asked to keep an eye on one.
---

Keep the PR green, current and answered until it merges or closes, without waiting on the user.

- Watch every open PR of the session at once with `python3 scripts/watch-prs.py <owner/repo#N | URL | N -R owner/repo>...` from this skill's directory, run in the background (`run_in_background`). It polls with backoff and exits at the first event, one line each: a failed or cancelled check, new feedback from others or bots, a conflict, a merge or close, and with `--until-green` checks passing with reviews settled. Exit 3 is its timeout (`--timeout`, 2h by default), 2 a bad argument or `gh` failure. Once every PR given is merged or closed it prints `nothing left to watch` and exits 0.
- Keep doing the rest of the work while it runs: the watcher is not a reason to stop or wait, and the stop check leaves it running. Pass `--until-green` on your own PRs.
- Act on each event, then start it again, also after a timeout. It remembers what it last saw per session (`--state-key` overrides), so a restart reports anything that arrived in between; `--reset` starts fresh. Never use `gh pr checks --watch`, which hangs on an approval job, and never hand-roll sleep, poll or trigger loops.
- Every failed check is an event, required or optional: our own PRs' optional failures matter. Approval holds never block. Add other checks to skip with `--ignore-check <glob>` or one glob per line in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/watch-pr`.
- Bot acknowledgements, usage-limit notices and preview-deploy comments are not events. Add other bot comments to skip with a `noise <regex>` line in the same file. An edited bot comment counts as new, so a re-review that only edits a comment is seen.
- On a PR you authored, the watcher resolves a bot's review thread itself, with no reply, only when every comment in it is by that bot, it was opened on a commit before the head, and the same bot's summary says it reviewed the head with no actionable comments, with no review of the head that has findings. It prints one line per thread it resolves, then reads the PR again, and reopens and reports any of those threads that got a new comment meanwhile. Every other thread stays open; never resolve a thread yourself.
- Reproduce CI failures locally and fix them. Resolve conflicts by merging the target in; never rebase or force-push published commits.
- Check each review comment against the code and prove whether it holds before changing anything.
- Commit fixes as follow-ups via `git-commit` and keep the body current via `write-pr`. Draft replies in the user's voice, without commit hashes, and post them only after the user approves the exact text.
- Request automated reviews as soon as the PR opens by adding `--request-review` to the watcher, and work their findings. It posts the first configured review trigger only while the PR is a Draft, once per head commit and, when the reviewer answers that it is rate limited, once more after the wait. A Ready PR is reviewed automatically, so it posts nothing there. Never post a trigger chained with other commands.
- When it reports a green Draft and the work is finished, end your reply with exactly `Mark <owner/repo>#<N> Ready for review?`, and run `gh pr ready` only after the user says yes. Marking Ready is the user's call.
- After a merge, end your reply with exactly `Release <owner/repo> at <sha> to production?`, and only after the user says yes in chat run `python3 <this skill's directory>/scripts/release.py <owner/repo> <sha>` with the absolute path, on its own and with nothing added; never approve, rerun or roll back a CI deploy any other way, including the browser.
- When it merges or closes, report what changed and stop.
