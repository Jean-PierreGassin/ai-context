---
name: write-pr
description: Draft, open and edit pull requests. Use when writing a PR title, body or review focus, or changing a PR's state.
---

Keep each PR small, focused, and safe to deploy on its own (avoid artificially tiny PRs unless necessary; offer a split when a PR mixes unrelated changes).

Check `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-pr` first: the user's PR rules beat this skill.

## How to open a PR

1. Run `python3 scripts/pr-context.py` (in this skill's directory; optionally pass `<target-ref>`) to check branch sync, commits, changed files, and any repo PR template. Sync the branch with its target if behind.
2. Run formatting, lint, static analysis, and change-scoped tests (leave the full suite to CI).
3. Run one `review-code` review on the branch diff and fix confirmed findings.
4. If the repo requests reviewers by a bot's risk rating or by changed paths, forecast it before opening (see [Review gates](#review-gates)).
5. Write the title and main context, and pick the target branch and state: Draft unless the user asked for Ready.
6. Fill in the repo's PR template with that context unchanged, and once the user has approved the push (asking you to open the PR counts), open the PR without asking again and assign it to the author. Report the title, target, state, and link.
7. Keep the body updated as the PR evolves.
8. Right after opening, start `watch-pr`. Request the repo's automated reviews (for example by mentioning a review bot) straight away on a Ready PR, and on a Draft only once the user has reviewed it and says to. Leave marking a Draft Ready to the user.

## Review gates

Some repos request reviewers automatically: a workflow reads a bot's merge risk rating (for example CodeRabbit's), or runs only when certain paths change. The bot rates a PR only once it reviews it, after opening (or, on a Draft, once its review is requested), so forecast its rating before opening, and again before requesting a Draft's review if it changed since, so the user is not surprised by a review request:

1. Run `python3 scripts/review-gates.py` (optionally pass `<target-ref>`). `path_gates` lists each pull request workflow whose `paths` or `paths-ignore` filter the diff triggers, with the files. Read each one to see whether it requests reviewers.
2. Learn the rating from the bot's own ratings: read its comments on about 100 recent PRs (`gh api repos/<owner>/<repo>/issues/<number>/comments`), and note what each level was given for and how often. Do not assume a domain or size rule it did not show.
3. Judge the `review-code` findings, the ticket and the PR body against what earned the levels that request reviewers. Size raises the odds but rarely decides the rating.
4. When the forecast or a path gate would request reviewers, do not open. Report the forecast, each reason with file and line, and the matched path gates, then wait for the user to choose: fix, accept, or split.

## What goes in it

- **Title:** the smallest meaningful unit and what it does. For a bugfix, lead with the broken behaviour being restored and its established cause (for example `Fix <symptom> caused by <cause>`), not a config or code tweak.
- **Context:** why it exists, what state it leaves behind, and what stays untouched. Skip implementation history.
- **Review focus:** where reviewers should look, what parts are mechanical, and neighbouring PRs in the sequence.

Use the repo template, or [body-template.md](assets/body-template.md) if there isn't one. Link the ticket key, state facts as facts and doubts as doubts, and add screenshots for visible changes. Get explicit approval before posting any comment. Commit subjects follow `git-commit`.
