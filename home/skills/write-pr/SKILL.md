---
name: write-pr
description: Draft, open and edit pull requests. Use when writing a title, body or review focus, or changing a pull request's state.
---

1. Sync with the target. If the branch mixes unrelated changes, offer a split.
2. Finish `prove-change` on the last commit.
3. If workflows request people by path or by a bot's risk rating, read them first. Should this change summon reviewers, report why and wait for the user.
4. Open it as a Draft assigned to the user, unless they asked for Ready. Then start `watch-pr`.

## Writing

- The repository's enforced template and conventions win. Recent history alone is not a convention.
- Title: short and plain, ticket key first when there is one, then the area if the repository has several. A bug fix leads with the behaviour it restores. No emoji, no `fix:` prefix unless the repository asks for it.
- Body: the shortest true answer under each heading, one line per point. Don't restate the diff, the ticket or another section.

```text
Ticket: [KEY-123](link)

**Description:** why it exists, what it leaves, what stays the same.

**Reproduction:** steps, for bugs only.

**Changes:** what behaves differently, without identifiers or paths.

**Testing:** what was run by hand, where, and which cases. For a bug, whether data needs a fix or a retry.

**Review focus:** where to look, what is mechanical and what proves it.

**Kept findings:** `path:line`: reason, for each style finding kept.

**Rollback:** only when `git revert` is not enough.
```

- Leave out suite counts, CI results, checkboxes and session history.
- Add before and after screenshots for anything visible. Leave blocks that bots add alone.
- Link every reference. Name tickets or roles, never colleagues.
- Replies go out as the user: their voice, no commit hashes, and only with their yes to the exact text.
