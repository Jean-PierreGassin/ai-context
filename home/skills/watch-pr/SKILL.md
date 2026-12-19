---
name: watch-pr
description: Watch an open pull request for failed checks, conflicts and feedback, and act on each. Use right after opening one, or when asked to keep an eye on one.
---

Run this in the background and keep working:

`python3 ~/.agents/tools/watch_pr.py <owner/name> <number>`

It exits at the first new event, or after an hour with `nothing new`, and remembers what it told you. Act, then start it again until the pull request is merged or closed.

- **Failed check**: open its link with whatever is signed in, reproduce it locally, fix it. If you cannot read it, give the user the link and say so.
- **Conflict**: merge the target in.
- **Pending for good**: a check that waits for a person, such as a deploy or staging hold, is not a failure. Judge the rest, and read the deploy itself to tell whether it is live.
- **Feedback**: prove each point against the code before changing anything. Settle all of it in one batch, then push once. Draft replies for the user's yes.
- **Green**: if the work is finished and `write-pr` has nothing left to update in the description, ask `Mark <owner/name>#<number> Ready for review?`, or follow the merge rule when the repository is listed in `~/.config/agents/merge-allowed`.
- **Merged**: move the ticket. `~/.config/agents/release` says which repositories deploy on merge or on a tag. If this one needs a release step or a waiting approval, ask for the user's yes with its link. If the pull request's author is the signed-in `gh` user, clean up without asking:
  - For a worktree, from outside its folder, run `python3 ~/.agents/tools/remove_worktree.py <path>`. It removes the worktree and local branch.
  - In a main checkout, when `git merge-base --is-ancestor <branch> <headRefOid>` passes, and `git status` is clean if the branch is checked out: switch to trunk, then `git branch -D <branch>`.
  - When `git ls-remote origin <branch>` shows the merged head and `gh pr list --base <branch>` lists no pull request: `git push origin --delete <branch>`.
  - When a step refuses, keep what it would remove and say why.

If the repository uses a review bot, ask it for a review only on a Draft, once its checks are done, and once per commit. Wait for that review before the next push. A Ready pull request is reviewed on its own.
