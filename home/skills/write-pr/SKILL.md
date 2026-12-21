---
name: write-pr
description: Draft, open and edit pull requests. Use when writing a title or body, or changing a pull request's state.
---

1. If the branch mixes unrelated changes, split it into one pull request per focus without asking.
2. Finish `prove-change` on the last commit.
3. If workflows request people by path or by a bot's risk rating, read them first. Should this change summon reviewers, report why and wait for the user.
4. Open it as a Draft assigned to the user (`--assignee @me`), unless they asked for Ready. A pull request you work on without an assignee gets one: `gh pr edit <number> --add-assignee @me`. When it waits for them, your message gives its level and the reason `risk.py` prints.
5. Never push to main or master: every change reaches them through a merged pull request. Amp-hosted skill and plugin repositories are the exception: they publish by pushing to main.

## Writing

- The repository's enforced template and conventions win. Recent history alone is not a convention.
- Title: ticket key first when there is one, then what now happens, in plain words. No emoji or `fix:` prefix.
- Body: lead with what it does, in this shape: "This pull request adds X, because Y. It helps with Z. Later we plan to ...". Keep only the parts that apply. Then a before and after table, for several cases or any visible change, with its pictures. No headings, no change type, nothing else besides the table and its pictures.
- Describe only the change. Leave out how it got here: its risk level and why, its final check, review rounds and what the guard decided.
- The table shows what a person sees or runs, one row per case, the known gaps included.
- Leave out what CI already shows: test runs, lint results, "tests pass", suite counts. Add a line on what you tried by hand only when CI cannot show it.
- Name code only where the reader runs or types it. Describe what it does, not where it lives.
- Link the ticket and earlier pull requests. Name tickets or roles, never colleagues.
- After every push, read the body against the diff again and fix what drifted. Leave blocks that bots add alone.
- Replies go out as the user: their voice, no commit hashes.

## Pictures

A change people can see gets a before and after table, even for one case: screenshots, or a short recording for motion. One with nothing visible gets no pictures.

1. Capture before and after in the orb, from the same page at the same viewport size and crop.
2. Use only test or seeded data: never real customer names, emails or other personal data. Blur anything that slips in.
3. Publish each with `thread_file_url` and `public: true`. In a cell, embed it at a fixed width so pictures stay readable and even: `<img src="url" alt="what it shows" width="400">`.
4. GitHub does not play videos hosted elsewhere. For motion, make a GIF, publish it, and put it in the cell with the video linked under it: `<img src="gif url" alt="..." width="400"><br>[Video](video url)`. `ffmpeg -i demo.mp4 -vf "fps=10,scale=800:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse" -loop 0 demo.gif`

A visible change:

```text
[ABC-123](link). This pull request pages through every event on the venue page, soonest first, because it showed only the 10 furthest away and the next shows dropped off.

| | Before | After |
|---|---|---|
| Venue with 30 events | <img src="url" alt="10 events, furthest first" width="400"> | <img src="url" alt="25 per page, soonest first" width="400"> |
| Moving to page 2 | Not reachable | <img src="gif url" alt="Page 2 loading, newest first" width="400"><br>[Video](video url) |
```

A bug:

```text
[ABC-124](link). This pull request makes exports hold every matching row, because they stopped at the first page and still reported success. A run that stops early now fails.

| Export of | Before | After |
|---|---|---|
| 340 matching rows | 25 rows, marked complete | 340 rows |
| A run cut off halfway | Marked complete | Marked failed, no file kept |
```

A change that should do nothing visible:

```text
[ABC-125](link). This pull request moves how report files are built into one place. It helps scheduled exports (#404), which build on it next. Nothing a person sees changes: three reports compared before and after came out byte for byte the same.
```
