---
name: verify
description: Verify finished work end to end before reporting it done, combining automated checks, mutation-proving tests, and real runtime or visual checks. Use when work looks done, before presenting a diff, or before claiming a fix works.
---

`${XDG_CONFIG_HOME:-$HOME/.config}/agents/verify` and the project's instructions say how to start the app, its URL, dev auth and log paths.

1. State the goal and the original problem. Reproduce the problem where it actually shows (on trunk or before the change), then show it gone after.
2. Run `sh <agents>/hooks/verify-changes.sh handoff` from the repo root (the repo's `.agents/` or `~/.agents/`) and fix what it flags.
3. Run the checks the diff calls for, using this skill's `scripts/`:
   - Changed tests: `python3 scripts/prove-tests.py -- <test command>` proves they fail on trunk.
   - HTTP or API: `python3 scripts/verify-http.py --url <url> --expect-status <code>`, with `--log-file <path>` when there are logs.
   - CLI or scripts: `python3 scripts/verify-cli.py -- <command>` on realistic input.
   - Agent hooks: `python3 scripts/verify-hook.py --settings <file> --expect-output <text> -- <prompt>` runs one headless session with your PATH and a throwaway folder and state, so the other hooks still find their tools.
   - UI: walk the real flow in a headless browser with no console or HTTP errors, and look at the screenshots.
4. Fix and rerun until everything passes, without weakening assertions.
5. Report an Evidence section that opens with the goal and the problem before and after, then commands, observed output, and anything you couldn't verify. The Stop hook holds a "done" until a screenshot (UI changes) or a run on real input (other code) follows the last edit and the reply cites it.
