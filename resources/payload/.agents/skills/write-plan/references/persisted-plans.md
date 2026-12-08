Plans are local files a fresh session resumes cold, never committed; check none is staged before committing.

```text
$(git rev-parse --git-common-dir)/agents/work/{type}/{ticket-or-slug}/
├── CONTEXT.md
└── 01-{change-title}/PLAN.md
```

- `{type}` is `features`, `bugs`, `improvements` or `tasks`; `{ticket-or-slug}` is the ticket key or `{YYYY-MM-DD}-{short-description}`.
- Each `PLAN.md` covers one change and opens with "Start here", linking rather than copying: skills to load in order, files to read first (`CONTEXT.md`, related plans, project instructions, key source), ticket or why there is none, where to work, baseline and validation commands, first unchecked item.
- `CONTEXT.md` is current stack state, not a diary: location and branches, current item, expected uncommitted files, last checks and commit, PR state, history policy (rewrite before review, append after), decisions, exact next action.
- To resume, read `CONTEXT.md`, verify it against the repo, read the current `PLAN.md`, and report drift.
- Update both before review; after committing, record the commit, confirm a fresh session could resume, and stop before the next entry.
