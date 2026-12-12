# ai-context

One small set of rules, skills and checks for Claude Code and Codex. Install it on any machine: it looks at what is signed in there and adapts. Nothing about a company, a project or a machine is in this repository.

```sh
python3 install.py install     # copy it into place, keeping other tools' settings
python3 install.py rollback    # put back what was there before the last install
python3 install.py uninstall
```

It needs Python 3.12, Git, and `claude` or `codex`. `gh` adds pull requests, and `jq` the status line. Codex asks once whether to trust the hook.

It sets only what the harness needs. Your model, plugins and other choices stay, and so does a status line you already have. Three keys go into Codex's config: it works in a sandbox and asks a reviewer, not you, for anything outside it. One rule lets `final_check.py` alone run outside the sandbox without asking.

The final check sends your diff and evidence to a model, Claude or else Codex, for review. It does not ask each time.

Claude Code may not read or edit `.env` files with its own tools, but a shell command still can while its sandbox is off.

## How a change gets finished

```text
write-code -> commit -> prove-change -> Draft pull request -> watch-pr
                |            |          (refused until that commit passed)
     formatters, linters,    the project's recipe, evidence from a real run,
     style rules, hooks      then one fresh reviewer who sees only that
```

## What is here

| Path | For |
|---|---|
| `home/AGENTS.md` | The rules every session reads |
| `home/skills/` | How to do eleven kinds of work, loaded when one applies |
| `home/claude/`, `home/codex/` | Permissions, approval rules, the status line and the one hook |
| `home/tools/guard.py` | That hook. Refuses damage and asks before shared or public actions, using `shell`, `quoting`, `github`, `hook_skips`, `deletes`, `approvals`, `merges`, `leaks` and `commit` |
| `home/tools/style.py`, `style_rules/` | House style on changed lines |
| `home/tools/recipe.py` | Prints how to check this project |
| `home/tools/final_check.py` | Wants evidence (`evidence`), asks the reviewer (`reviewer`, `headless`), records the verdict per commit (`records`) |
| `home/tools/risk.py` | How much say the user wants in a change, L0 to L3 |
| `home/tools/prove_tests.py`, `watch_pr.py`, `remove_worktree.py` | Single steps the skills call |
| `home/tools/run_job.py`, `jobs/` | Unattended jobs, held to reading by `read_only` |
| `bloat.py`, `limits.toml` | Size caps. Raising one takes a pull request of its own |
| `install.py`, `tests/`, `.githooks/`, `.github/` | Installing and testing |

## Local facts

Everything in `~/.config/agents` is optional, stays on the machine, and is never changed by an install.

| File | Holds |
|---|---|
| `verify/<owner>-<name>.md` | A project's recipe, written by the first agent that had to work it out |
| `commit` | `format` or `lint`, then a repository glob, a path glob and a command with `$FILES` |
| `risk` | `category <name> L1 <repository glob> [path globs]` and `trigger <name> L3 path\|line <pattern> [-- follow-up]`. The first category that matches any changed file counts, then the highest trigger |
| `merge-allowed` | Repositories where finished, green work is merged without asking |
| `release` | What a merge does in each repository: `auto` or `tag` |
| `public-denylist` | Patterns that must never reach a public repository. To check pushes typed by hand too, run `python3 ~/.agents/tools/leaks.py "$1"` from a `pre-push` hook |
| `style-check` | `camel-case-constants <repository glob>`, where script constants are camelCase |
| `sources` | Where the jobs look. The first job run writes it from what it finds |
| `<skill name>` | Rules that beat that skill here |

With none of them, work ends as a Draft pull request for the user to read, and nothing is merged or released.

## Jobs

`python3 ~/.agents/tools/run_job.py brief`, `production-check` or `new-work`. Each is a fresh session that can only read, with a spending cap (`--budget`, in Claude Code only). It prints what needs the user, nothing when quiet, and fails when a source cannot be read. With `--draft`, a second session turns one sure fix into a Draft pull request.

None is switched on. To run one on a schedule, give that command to Claude Code's or Codex's own scheduler.

## Working on this repository

`git config core.hooksPath .githooks` runs the size caps and tests on each commit.
