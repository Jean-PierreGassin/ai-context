---
name: write-pr
description: Draft, open and edit pull requests. Use when writing a PR title, body or review focus, or changing a PR's state.
---

Check `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-pr` first: the user's PR rules beat this skill.

## Opening

1. Run `python3 scripts/pr-context.py [<target-ref>]` from this skill's directory for sync state, commits, files and the repo template; sync if behind.
2. Offer a split if the branch mixes unrelated changes.
3. Run the change-scoped checks and a `review-code` review of any commits no earlier review covered; fix confirmed findings.
4. Forecast review gates.
5. Fill the repo template or [body-template.md](assets/body-template.md), keeping given context unchanged.
6. Once the branch is pushed, open without asking: Draft unless Ready was asked for, assigned to the author. Report title, target, state and link.
7. Start `watch-pr`. Request automated reviews through its `--request-review`, which posts the trigger only on a Draft once the branch has settled, unless the review-gates forecast says that would request people. Never mark a Draft Ready.

## Review gates

If a workflow requests reviewers from a bot's risk rating or changed paths, forecast before opening and before requesting a Draft's review:

- `python3 scripts/review-gates.py [<target-ref>]` lists triggered workflows under `path_gates`; read each.
- Infer the bot's levels from its comments on about 100 recent PRs (`gh api repos/<owner>/<repo>/issues/<number>/comments`), assuming no rule it did not show.
- If reviewers would be requested, do not open: report the forecast with file-and-line reasons and matched gates, and wait for the user to fix, accept or split.

## Content

Repo-enforced templates and conventions win; recent history alone is not one.

- Title: short and plain, the smallest meaningful unit, the ticket key first when there is one; in a repo spanning several product areas, name the area next (`<KEY>: <Area> - <summary>`); a bugfix summary leads with the restored behaviour and its established cause. No emoji, size caveat or `fix:`-style prefix unless the repo enforces or documents one.
- Body: the shortest truthful answer per heading, one line per point, never restating the diff, ticket or another section. No session history.
- With a ticket, a linked `Ticket:` line first, or in the template's context section, even when the title has the key.
- Changes: behaviour, readable without the diff; identifiers and paths go in technical approach and review focus.
- Testing: only what we drove by hand with the user, naming the environment and cases. Never suite counts, CI or checkboxes. For a bug, say whether data needs fixing or a retry.
- Close with Review focus: where to look, what is mechanical and what proves it, neighbouring PRs.
- Style findings kept on the branch go after Review focus under a `Kept findings` heading, one line each as `` `path:line`: reason ``, every finding kept in the session's handoff replies.
- Before/after screenshots for visible changes. Leave auto-appended blocks (bot summaries, tracker footers) alone.
- Name and link every reference; tickets or roles, never colleagues. Facts as facts, doubts as doubts.
- Comments post as the user: reviewer replies in their voice, no commit hashes; none without the user's approval of the exact text.
- Voice: plain everyday words, short sentences, specific names; no preamble, summary close or labels about the text.
