---
name: write-pr
description: Draft, open and edit pull requests. Use when writing a PR title, body or review focus, or changing a PR's state.
---

Check `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-pr` first: the user's PR rules beat this skill.

## Opening

1. Run `python3 scripts/pr-context.py [<target-ref>]` from this skill's directory for sync state, commits, files and the repo template; sync if behind.
2. Offer a split if the branch mixes unrelated changes.
3. Run the change-scoped checks and one `review-code` review; fix confirmed findings.
4. Forecast review gates.
5. Fill the repo template or [body-template.md](assets/body-template.md), keeping given context unchanged.
6. Once the push is approved (a request to open counts), open without asking again: Draft unless Ready was asked for, assigned to the author. Report title, target, state and link.
7. Start `watch-pr`. Request automated reviews at once on a Ready PR; on a Draft only once the user has reviewed it and says to. Never mark a Draft Ready.

## Review gates

If a workflow requests reviewers from a bot's risk rating or changed paths, forecast before opening and before requesting a Draft's review:

- `python3 scripts/review-gates.py [<target-ref>]` lists triggered workflows under `path_gates`; read each.
- Infer the bot's levels from its comments on about 100 recent PRs (`gh api repos/<owner>/<repo>/issues/<number>/comments`), assuming no rule it did not show.
- If reviewers would be requested, do not open: report the forecast with file-and-line reasons and matched gates, and wait for the user to fix, accept or split.

## Content

- Title: the smallest meaningful unit and what it does; a bugfix leads with the restored behaviour and its established cause (`Fix <symptom> caused by <cause>`).
- Terse body: why, the state it leaves, what stays untouched. No implementation or session history.
- A linked `Ticket:` line first in the body, or in the template's context section, even when the title has the key.
- Review focus: where to look, what is mechanical and what proves it, neighbouring PRs.
- Screenshots for visible changes.
- Never post a comment without the user's approval of its exact text.
