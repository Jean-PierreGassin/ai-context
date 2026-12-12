# AI Context

`ai-context` installs shared instructions (`AGENTS.md`), skills, hooks and safety settings for Claude Code and Codex, globally or per project.

## Requirements

- macOS, Linux, WSL or Git Bash
- Bash 3.2+, Python 3.11+, `jq`
- Optional: [Task](https://taskfile.dev/docs/installation), [Gum](https://github.com/charmbracelet/gum#installation), [PyYAML](https://pypi.org/project/PyYAML/), [Plannotator](https://plannotator.ai)

## Install

```bash
git clone https://github.com/Jean-PierreGassin/ai-context.git "$HOME/.local/share/ai-context"
mkdir -p "$HOME/.local/bin"
printf '%s\n' '#!/usr/bin/env bash' 'exec "$HOME/.local/share/ai-context/bin/ai-context" "$@"' > "$HOME/.local/bin/ai-context"
chmod +x "$HOME/.local/bin/ai-context"
```

Put `~/.local/bin` on your `PATH`.

## Usage

```bash
ai-context install [--global] [--dry-run --verbose] [--no-interaction]
ai-context doctor [--global]
ai-context history [--global]
ai-context rollback [SNAPSHOT_ID] [--global]
ai-context hooks status
ai-context linters add LANGUAGE -- LINTER
```

Installs merge into your Claude and Codex settings and keep anything they don't manage (`--replace-config` overrides that). Every install saves a snapshot for `rollback`.

To update: `git -C "$HOME/.local/share/ai-context" pull --ff-only && ai-context install --global`.

## Hooks

| Hook | What it does |
| --- | --- |
| `block-no-verify` | Refuses `--no-verify` on git commands that run hooks |
| `block-rex-new` | Sends new agent tabs in Rex through `agent-tab.py`, so they share their area's session |
| `block-sed-in-place` | Refuses `sed -i`; use Edit or Write |
| `block-shell-edits` | Refuses file writes through a heredoc or an interpreter one-liner (`python3 -`, `node -e`, `perl -i`); use Edit or Write |
| `broad-delete` | Refuses recursive deletes of globs, variables or shared folders |
| `change-proof` | Records, per commit, that a Claude session ran the change, took a screenshot of it or had `code-reviewer` pass it |
| `explain-tool-errors` | Explains BSD flags given to GNU tools |
| `keep-cwd` | Refuses removing the folder the session runs in |
| `merge-gate` | Denies merges in headless runs |
| `migration-generator` | Points hand-written Laravel migrations to `make:migration` |
| `missing-module` | Suggests a one-off `uv run --with` for a missing Python module |
| `public-repo-guard` | Keeps terms from `public-denylist` out of public repositories |
| `release-gate` | Allows a production release only after your yes in chat |
| `review-trigger` | Allows posting a review-request comment; asks for any other PR comment |
| `session-name` | Names each session `<Area> - <Kind> - <what it does>` and its Rex tab |
| `shell-reads` | Explains why an edit after a shell read fails |
| `verify-changes` | Runs change checks on edited files (below) |
| `watch-pr` | Reminds Claude to watch a PR it opened or pushed to, and assigns you to a PR it opened with no assignee |

Every hook run is logged; `ai-context hooks status` shows crashes, timeouts and slow hooks.

## Change checks

`verify-changes` runs at each edit, at the end of each turn, and at handoff (`verify-changes.sh handoff`):

- **Style check:** flags new comments, nesting, long functions, magic numbers and per-language rules on added lines, using real linters (PHPStan, ESLint, Ruff, Clippy) where available. Keep a finding by listing it under `Kept findings` in the reply
- **Your checks:** lines in `verify-changes` as `<phase> <repository> <path glob> <command>`, with phases `edit`, `format`, `turn` and `handoff`, and `$FILES` for the matched files
- **Weakening:** flags edits matching `weakening` patterns, such as skipped tests or removed assertions
- **Finished-work claims:** a "Done" with no run or screenshot after the last edit is sent back once
- **Ticket state:** on ticket work (a key in the branch, PR title or session name), a "Done" is sent back once when Jira lags the PR: In Progress and assigned to you while editing or in Draft, In Review once Ready, Done once merged into a repository that deploys on merge or after its release succeeds. It reads the ticket with `acli` and asks you to confirm when it can't
- **Background commands:** a turn ending with a background command still running is sent back once
- **Response rules:** a reply matching a `response-rules` pattern is sent back once

## Release flow

After a merge, `watch-pr` runs `after-merge.py`, which reads `release` and prints one line:

```text
example/app circleci approve=hold   ->  Release app #12 "Add the refund screen" to production?
example/api auto                    ->  api #7 "Retry failed webhooks" ships on merge; nothing to release.
example/ui tag                      ->  ui #9 "Add the date picker" is merged; it ships with the next version tag.
(no line)                           ->  No release configured for docs.
```

Only a `circleci` line asks. After your yes, `release.py` approves that hold for the PR's merge commit and follows the deploy. `release-gate` checks the yes against that commit and allows one release per yes.

## Configuration

Settings live in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/`, one file each:

| File | Purpose |
| --- | --- |
| `release` | How each repository releases: `<owner/repo> circleci approve=<job> [never=<job>...]`, `auto` or `tag` |
| `merge-allowed` | Repositories whose finished, green PRs are marked Ready and merged without asking, headless included |
| `public-denylist` | Regexes kept out of public repositories |
| `review-triggers` | Comments that request an automated review |
| `watch-pr` | Check globs to ignore, `noise <regex>` bot comments, and `unreviewed <owner/repo>` for repositories no review bot covers |
| `session-name` | `<Area>: <globs> [# what the area covers]`; the description steers naming outside a repository, and a folder inside a listed one gets its area |
| `ticket-state` | `acli <path>` when the Atlassian CLI is not on `PATH` |
| `write-ticket` | `jira-site <url>`, `jira-email-command <command>` and `jira-token-command <command>`, each command printing its value, for moving a ticket from the backlog onto its board |
| `verify-changes` | Your change checks and evidence patterns |
| `style-check` | Repositories with camelCase constants, and rules that can't be kept |
| `weakening` | Patterns for weakened verification |
| `response-rules` | Patterns a reply must not contain |
| `linters/` | Your own linter entries and rules |

## Development

Skills live in `resources/payload/.agents/skills/` and are copied to `.claude/skills/` on install. Run `task test` (needs [ShellCheck](https://www.shellcheck.net/)). Evals are in [evals/](evals/README.md).

## License

MIT. See [LICENSE.md](LICENSE.md).
