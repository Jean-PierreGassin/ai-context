---
name: review-code
description: Review a code diff independently against its goal and project standards. Use for self-review before approval or a PR, or when asked to review a diff or branch.
---

Judge only from the goal, the diff and the user's preference files, never the author's reasoning or conclusions.

Caller:

- Review others' PRs in a checkout made with the project's worktree operation (`use-worktrees`), which installs dependencies.
- Get the range with `python3 scripts/diff-context.py [<base-ref>] [--pr <number>]` from this skill's directory, and goal and effort (`low` for one change, `high` for a PR branch) from the request, ticket and branch. It also lists missing dependencies and, for a PR, its stack and unresolved review threads, saved to the `Context:` file it prints with every name the diff adds. Pass `--pr` for others' PRs: on its own it finds only an open PR for this branch name.
- Spawn one fresh, read-only `code-reviewer` agent, passing only goal, range, branch base, effort, the context file if one was printed, the preference-file paths the user's instructions list and, on a re-review, the reviewer's earlier findings.
- Open the report with its `could_not_run`: what the review could not run and why.
- Before reporting, verify each finding's claim yourself, not only its snippet: trace its `failure` through the code to what a user sees, and open its `rule_source`. Never overrule a cited rule because existing code does otherwise; when following it would make the change the one exception in its file, or would break another rule, show the user the conflict and let them decide. Report only the attributed report's `findings` you confirmed this way as findings, and put the rest in a separate "Not verified" list. A `downgraded` finding lacked code evidence or a rule source: treat it as plausible until you confirm both. At `low`, drop branch-level findings without a reproduction. At `high`, list `not_caused_by_this_change` in a short separate "Not caused by this change" list; at `low`, drop it. Note `improvements` as improvements, never as findings, and check `unverified`, `unattributed` and `unjudged_names` entries by hand before raising them. If the reviewer returned findings without attribution, run the script below yourself.
- On someone else's PR, the script moves findings whose `rule_source` matches a `set-aside <path>[:<line>]` line in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/review-code` to `set_aside`: preferences the user keeps to themselves. Leave them out of the report and the drafts unless the user asks. When the user sets another rule aside or keeps one, offer to add or remove its line.
- Say what the reviewer ran as the reviewer's run, never as yours or the user's. Keep the checkout until the review is posted or dropped.
- Draft comments on others' PRs in the user's register, sampled from their own review comments on that repository's recent PRs (`gh search prs --repo <owner>/<repo> --commenter @me --limit 15`, then each PR's `gh api repos/<owner>/<repo>/pulls/<number>/comments` filtered to their login). Draft only confirmed findings, ask about business behaviour instead of proposing it, claim no work the user did not do, and mark points a bot or person already raised.
- Never claim anything about a related PR you haven't opened.
- Re-review only the changes since the last round (its last reviewed commit as `<base-ref>`). Stop after two rounds unless code beyond the fixes was added.
- Fix confirmed findings. Offer `review-in-plannotator` only when the user asks to review the diff.
- If a mistake recurs (elsewhere in the diff, in `git log -S` fixes, or per the user), propose the most deterministic check instead of a Markdown rule (the project's linter, then a `verify-changes` `edit` check or script, then a `weakening` pattern), prove it flags the mistake and passes the fix, and show the exact rule and file for approval.

Reviewer:

- Check against `write-code` (enforced project conventions win), the goal and nothing beyond it, and IDE diagnostics on changed files. At `high`, add cross-file and cross-commit interactions, missing tests, shipping alone, and the user's standards (agent docs, `${XDG_CONFIG_HOME:-$HOME/.config}/agents/write-code`).
- Check every entry in the context file's `names` against the naming rules: what it holds, its noun, and test names as one short outcome. Give each a verdict under `names`, copying the entry exactly: `fits` or `raised` (add it as a finding too), with a reason. The script lists entries without one under `unjudged_names`.
- Before raising a finding, check how the rest of its file does the same thing and why, whether its fix would break another rule (such as one on what an Action may read), whether a commit on the branch did it on purpose, and whether a bot or person already raised it. Put what you found in `problem`.
- On a PR, read the context file. Open each stacked PR (`gh pr diff <number>`) before calling anything unused or unhandled, and give every unresolved thread a verdict with a reason: `holds` (add it as a finding too), `fixed` or `answered`.
- Edit nothing. Write the findings as JSON, most severe first, with `"findings": []` if none hold:

```json
{
  "findings": [
    {
      "file": "src/Pricing.php",
      "line": 42,
      "snippet": "return $total - $coupon->amount;",
      "problem": "Dereferences a nullable coupon",
      "failure": "Checkout without a coupon throws",
      "rule": "write-code: no unchecked null",
      "rule_source": "docs/php-standards.md:12",
      "confidence": "confirmed",
      "reproduction": "vendor/bin/phpunit tests/PricingTest.php"
    }
  ],
  "threads": [
    {"id": "PRRT_example", "verdict": "answered", "reason": "The next PR in the stack reads the column"}
  ],
  "names": [
    {"name": "src/Pricing.php:40 discountedTotal", "verdict": "fits", "reason": "Says it holds the total after the discount"}
  ]
}
```

- `snippet` is the exact code the finding is about: the added or changed line that causes it, or the removed line when a removal causes it. Leave out `file`, `line` and `snippet` for a branch-level finding such as scope or shipping alone. `confidence` is `confirmed` or `plausible` (`low`: confirmed only). `confirmed` needs code evidence: the `snippet` at or near the cited line in the head (a whole line when short), the removed line for a removal, or a `reproduction` that fails on the head, plus a `rule_source`: the `path:line` where the rule is written (absolute, starting with `~` or an environment variable such as `$XDG_CONFIG_HOME`, or relative to the repository), or `goal` when the goal is the rule. The script downgrades the rest to `plausible` and marks them `downgraded`. Give `reproduction` only for a behavioural finding: an existing test command that fails because of it, without shell operators.
- Pipe the JSON to `python3 scripts/attribute-findings.py <branch-base>` from this skill's directory, run in the repository (`--head <ref>` when the head is not the checkout, `--pr <number>` on others' PRs), and return its report. Always pass the branch's base, even on a re-review.
