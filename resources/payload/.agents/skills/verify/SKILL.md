---
name: verify
description: Verify finished work end to end before reporting it done, combining automated checks, mutation-proving tests, and real runtime or visual checks. Use when work looks done, before presenting a diff, or before claiming a fix works.
---

`${XDG_CONFIG_HOME:-$HOME/.config}/agents/verify` and the project's instructions say how to start the app, its URL, dev auth and log paths.

1. Run `sh <agents>/hooks/verify-changes.sh handoff` from the repo root (the repo's `.agents/` or `~/.agents/`) and fix what it flags.
2. Run the checks the diff calls for, using this skill's `scripts/`:
   - Changed tests: `python3 scripts/prove-tests.py -- <test command>` proves they fail on trunk.
   - HTTP or API: `python3 scripts/verify-http.py --url <url> --expect-status <code>`, with `--log-file <path>` when there are logs.
   - CLI or scripts: `python3 scripts/verify-cli.py -- <command>` on realistic input.
   - UI: walk the real flow in a headless browser with no console or HTTP errors, and look at the screenshots.
3. Fix and rerun until everything passes, without weakening assertions.
4. Report an Evidence section: commands, observed output, and anything you couldn't verify.
