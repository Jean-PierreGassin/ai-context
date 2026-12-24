---
name: watch-pr
description: Watch an open pull request for failed checks, conflicts and feedback, and act on each. Use right after opening one, or when asked to keep an eye on one.
---

Run this in the background and keep working:

`python3 ~/.agents/tools/watch_pr.py <owner/name> <number>`

It exits at the first new event, or after an hour with `nothing new`, and remembers what it told you. Act, then start it again until the pull request is merged or closed.

- **Failed check**: open its link with whatever is signed in, reproduce it locally, fix it. If a lint, format or static analysis check also reports findings this branch didn't cause, fix only its own and tell the user about the rest. If you cannot read it, give the user the link and say so.
- **Trunk red**: when a check fails on the target branch too, or the fix belongs on it, never just wait. Schedule a check of the target branch's latest CI every 15 minutes, because a CI subscription follows one commit and misses the fix. Once it is green, merge the target in, push and carry on without asking. Clear the schedule then, or when the pull request merges or closes first.
- **Conflict**: merge the target in.
- **Pending for good**: a check that waits for a person, such as a deploy or staging hold, is not a failure, and Ready does not wait for it. Judge the rest, and read the deploy itself to tell whether it is live.
- **Feedback**: prove each point against the code before changing anything. Settle all of it in one batch, then push once. Draft replies for the user's yes.
- **Green**: if the work is finished and `write-pr` has nothing left to update in the description, ask `Mark <owner/name>#<number> Ready for review?`, or follow the merge rule when the repository is listed in `~/.config/agents/merge-allowed`.
- **Merged**: move the ticket. `~/.config/agents/release` says which repositories deploy on merge or on a tag. If this one needs a release step or a waiting approval, ask for the user's yes with its link. Then clean up.

If the repository uses a review bot, ask it for a review only on a Draft, once its checks are done, and once per commit. Wait for that review before the next push. A Ready pull request is reviewed on its own.

## Clean up after the merge

Do this without asking when the signed-in `gh` user wrote the pull request and its branch was made for it alone. When a step refuses, keep what it would remove and say why.

1. Get the branch and its last commit: `gh pr view <number> --json headRefName,headRefOid`, then `git fetch origin`.
2. In a worktree: from outside its folder, `python3 ~/.agents/tools/remove_worktree.py <path>`, which removes the local branch too.
3. In the main checkout: only if `git merge-base --is-ancestor <headRefName> <headRefOid>` passes, switch to trunk when that branch is checked out and `git status` is clean, then `git branch -D <headRefName>`.
4. On the remote: only if `git ls-remote origin <headRefName>` still shows `<headRefOid>` and `gh pr list --base <headRefName>` is empty, `git push origin --delete <headRefName>`.
