---
name: write-pr
description: Draft, open and edit pull requests. Use when writing a title or body, or changing a pull request's state.
---

1. If the branch mixes unrelated changes, offer a split.
2. Finish `prove-change` on the last commit.
3. If workflows request people by path or by a bot's risk rating, read them first. Should this change summon reviewers, report why and wait for the user.
4. Open it as a Draft assigned to the user, unless they asked for Ready.
5. Never push to main or master: every change reaches them through a merged pull request. Amp-hosted skill and plugin repositories are the exception: they publish by pushing to main.

## Writing

- The repository's enforced template and conventions win. Recent history alone is not a convention.
- Title: ticket key first when there is one, then what now happens, in plain words. No emoji or `fix:` prefix.
- Body: one or two sentences on what was wrong or missing and what happens now, a before and after table, then one line of proof. No headings, no change type, nothing else.
- The table shows what a person sees or runs: a screenshot in each cell for a visible change, otherwise the action and its result. One row per case, the known gaps included.
- Proof: what you ran on the real thing, and the test that fails without the change. Leave out suite counts and CI results.
- Name code only where the reader runs or types it. Describe what it does, not where it lives.
- Link the ticket and earlier pull requests. Name tickets or roles, never colleagues.
- After every push, read the body against the diff again and fix what drifted. Leave blocks that bots add alone.
- Replies go out as the user: their voice, no commit hashes.

A visible change:

```text
[ABC-123](link). The venue page showed only the 10 events furthest away, so the next shows dropped off. It now pages through every event, soonest first.

| | Before | After |
|---|---|---|
| Venue with 30 events | ![10 events, furthest first](url) | ![25 per page, soonest first](url) |
| Page 2 | Not reachable | ![The past events, newest first](url) |

Proof: checked on a venue seeded with 30 events. A new test covers the order across both pages.
```

A bug:

```text
[ABC-124](link). Exports stopped at the first page and still reported success. They now hold every matching row, and a run that stops early fails.

| Export of | Before | After |
|---|---|---|
| 340 matching rows | 25 rows, marked complete | 340 rows |
| A run cut off halfway | Marked complete | Marked failed, no file kept |

Proof: exported 340 rows from the staging copy. A new test fails without the fix.
```

A change that should do nothing visible:

```text
[ABC-125](link). Moves how report files are built into one place, before scheduled exports (#404) build on it. Nothing a person sees changes.

| Report | Before | After |
|---|---|---|
| Sales, last month | sales.csv | The same file, byte for byte |

Proof: compared three reports before and after. The existing report tests pass unchanged.
```
