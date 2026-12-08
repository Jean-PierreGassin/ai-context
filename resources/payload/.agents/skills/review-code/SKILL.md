---
name: review-code
description: Review a code diff independently against its goal and project standards. Use for self-review before approval or a PR, or when asked to review a diff or branch.
---

Judge only from the goal, the diff and the user's preference files, never the author's reasoning or conclusions.

Caller:

- Get the range with `python3 scripts/diff-context.py [<base-ref>]` from this skill's directory, and goal and effort (`low` for one change, `high` for a PR branch) from the request, ticket and branch.
- Spawn one fresh, read-only `code-reviewer` agent, passing only goal, range, effort, the preference-file paths the user's instructions list and, on a re-review, the reviewer's earlier findings.
- Re-review only the changes since the last round (its last reviewed commit as `<base-ref>`). Stop after two rounds unless code beyond the fixes was added.
- Fix confirmed findings. Offer `review-in-plannotator` only when the user asks to review the diff.
- If a mistake recurs (elsewhere in the diff, in `git log -S` fixes, or per the user), propose the most deterministic check instead of a Markdown rule (the project's linter, then a `verify-changes` `edit` check or script, then a `weakening` pattern), prove it flags the mistake and passes the fix, and show the exact rule and file for approval.

Reviewer:

- Check against `write-code` (enforced project conventions win), the goal and nothing beyond it, and IDE diagnostics on changed files. At `high`, add cross-file and cross-commit interactions, missing tests, shipping alone, and the user's standards (agent docs, `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-code`).
- Report most severe first: file, line, problem, failure case, the rule broken, confirmed or plausible (`low`: confirmed only). Edit nothing; say "no findings" if none hold.
