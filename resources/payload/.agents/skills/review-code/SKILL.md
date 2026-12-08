---
name: review-code
description: Review a code diff independently against its goal and project standards. Use for self-review before approval or a PR, or when asked to review a diff or branch.
---

Judge only from the goal, the diff and the user's preference files, never the author's reasoning or conclusions.

Caller:

- Get the range with `python3 scripts/diff-context.py [<base-ref>]` from this skill's directory, and goal and effort (`low` for one change, `high` for a PR branch) from the request, ticket and branch.
- Spawn one fresh, read-only `code-reviewer` agent, passing only goal, range, branch base, effort, the preference-file paths the user's instructions list and, on a re-review, the reviewer's earlier findings.
- Report only the attributed report's `findings` as findings. At `high`, list `not_caused_by_this_change` in a short separate "Not caused by this change" list; at `low`, drop it. Note `improvements` as improvements, never as findings, and check `unverified` and `unattributed` entries by hand before raising them. If the reviewer returned findings without attribution, run the script below yourself.
- Re-review only the changes since the last round (its last reviewed commit as `<base-ref>`). Stop after two rounds unless code beyond the fixes was added.
- Fix confirmed findings. Offer `review-in-plannotator` only when the user asks to review the diff.
- If a mistake recurs (elsewhere in the diff, in `git log -S` fixes, or per the user), propose the most deterministic check instead of a Markdown rule (the project's linter, then a `verify-changes` `edit` check or script, then a `weakening` pattern), prove it flags the mistake and passes the fix, and show the exact rule and file for approval.

Reviewer:

- Check against `write-code` (enforced project conventions win), the goal and nothing beyond it, and IDE diagnostics on changed files. At `high`, add cross-file and cross-commit interactions, missing tests, shipping alone, and the user's standards (agent docs, `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-code`).
- Edit nothing. Write the findings as JSON, most severe first, `[]` if none hold:

```json
[
  {
    "file": "src/Pricing.php",
    "line": 42,
    "snippet": "return $total - $coupon->amount;",
    "problem": "Dereferences a nullable coupon",
    "failure": "Checkout without a coupon throws",
    "rule": "write-code: no unchecked null",
    "confidence": "confirmed",
    "reproduction": "vendor/bin/phpunit tests/PricingTest.php"
  }
]
```

- `snippet` is the exact code the finding is about: the added or changed line that causes it, or the removed line when a removal causes it. Leave out `file`, `line` and `snippet` for a branch-level finding such as scope or shipping alone. `confidence` is `confirmed` or `plausible` (`low`: confirmed only). Give `reproduction` only for a behavioural finding: an existing test command that fails because of it, without shell operators.
- Pipe the JSON to `python3 scripts/attribute-findings.py <branch-base>` from this skill's directory, run in the repository (`--head <ref>` when the head is not the checkout), and return its report. Always pass the branch's base, even on a re-review.
