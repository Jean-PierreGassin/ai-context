---
name: write-pr
description: Draft, open and edit pull requests. Use when writing a title, body or review focus, or changing a pull request's state.
---

1. If the branch mixes unrelated changes, offer a split.
2. Finish `prove-change` on the last commit.
3. If workflows request people by path or by a bot's risk rating, read them first. Should this change summon reviewers, report why and wait for the user.
4. Open it as a Draft assigned to the user, unless they asked for Ready.

## Writing

- The repository's enforced template and conventions win. Recent history alone is not a convention.
- Title: short and plain, ticket key first when there is one, then the area if the repository has several. A bug fix leads with the behaviour it restores. No emoji, no `fix:` prefix unless the repository asks for it.
- Body: the template below when the repository has none. Keep it short, and drop every section that has nothing to say.

```text
This pull request <what it does and what it should achieve>. It was needed because <the problem, and what it caused>.

- [KEY-123](link), preview, earlier pull request

## Designs

Before and after, only when something visible changes.

## Test steps

- [ ] Go to `/a-page`
- [ ] Press "Save"
- [ ] You should see ...

## Other notes

What is left for later. For review: where to look first, what is mechanical and what proves it. Kept style findings with their reason. For a bug: whether data needs a fix or a retry. The rollback, when `git revert` is not enough.
```

- Open with prose a newcomer understands, without a heading: "This pull request reduces the memory the export uses between 9:00 and 17:00. It was needed because containers ran out of memory and crashed, which also held up the queues."
- Test steps are for a person to follow. Tick the ones you ran yourself on the real thing. A step nobody can run yet goes under Other notes with the reason. For a bug, start with how to reproduce it.
- After every push, and before Ready, read the description against the diff again: correct the prose, untick steps that the push could have broken, run them and tick them. The same goes for checkboxes in a repository's own template. Leave the ones meant for a reviewer to them.
- Leave out suite counts, CI results, session history and a retelling of the diff. Leave blocks that bots add alone.
- Link every reference. Name tickets or roles, never colleagues.
- Replies go out as the user: their voice, no commit hashes.
