# ai-context

Shared working rules, skills and automated checks for AI coding agents, installed once per machine and used in every project.

Coding agents are quick to say a change is done. Here they have to show it: each change is run for real, judged by an independent reviewer, and held back from a pull request until that exact commit passes. Anything specific to a machine or a project stays outside this repository.

## Features

- **Rules:** one short `AGENTS.md` on scope, proof, Git and approvals.
- **Skills:** twelve guides for planning, coding, testing, documentation, reviews, pull requests and tickets, loaded only when they apply.
- **Guard:** refuses destructive commands, skipped Git hooks and leaked secrets, and asks before anything shared or public.
- **Style checks:** formatters, linters and house rules run on the changed lines of every commit an agent makes.
- **Final check:** an independent reviewer sees only the goal, the diff and the evidence, and its verdict belongs to one commit.
- **Jobs:** optional read-only runs that triage new work, check production or write a short brief.

## Requirements

- Python 3.12 and Git
- At least one supported agent, see [Compatibility](#compatibility)
- Optional: `gh` for pull requests

## Quick start

```sh
git clone https://github.com/Jean-PierreGassin/ai-context.git
cd ai-context
python3 install.py install
```

Start a new agent session in any project. It now follows the rules and picks up the skills by itself.

The installer adds to your existing settings and keeps your model and plugins. Where both set the same option, such as the sandbox or approval mode, this project's value wins until you uninstall. It also lets the final check run without asking. `python3 install.py rollback` undoes the last install, and `python3 install.py uninstall` takes out what it installed and puts your own values back.

## Configuration

Settings are optional files in `~/.config/agents`. An install never changes them.

| File | Purpose |
|---|---|
| `verify/<owner>-<name>.md` | How to run and check a project, written the first time an agent works it out |
| `commit` | `format` or `lint`, a repository glob, a path glob and a command with `$FILES` |
| `risk` | How much say you want, L0 (none) to L3 (you decide): `category <name> L1 <repository glob> [path globs]`, first match wins, then the highest `trigger <name> L3 path\|line <pattern> [-- follow-up]` |
| `merge-allowed` | Repositories where finished, low-risk work is merged without asking |
| `release` | What releases each repository: `auto` (a merge) or `tag` |
| `public-denylist` | Patterns that must never reach a public repository. For pushes you type, call `python3 ~/.agents/tools/leaks.py "$1"` in a `pre-push` hook |
| `style-check` | `camel-case-constants <repository glob>` for camelCase script constants |
| `sources` | Where the jobs look. The first run writes it |
| `<skill name>` | Local rules that override that skill |

Run a job with `python3 ~/.agents/tools/run_job.py brief`, `production-check` or `new-work`. It only reads, and prints what needs you. `--draft` lets a second session open one Draft fix. None runs on its own: add the command to a scheduler.

## How it works

```text
write code -> commit -> prove the change -> draft pull request -> watch it
                |              |
     style checks run    real run, evidence,
     on changed lines    independent review
```

The reviewer is a separate model session, started with the first supported agent on the machine that answers. The diff and the evidence go to that agent's provider, which may not be the one you work with: [Compatibility](#compatibility) gives the order. With no settings at all, work ends as a draft pull request for you to read. Nothing is merged or released.

## Compatibility

Rules and skills are plain Markdown in the open `AGENTS.md` and `SKILL.md` formats, and the checks are command-line Python.

| Agent | Rules and skills | Guard | Final check reviewer |
|---|---|---|---|
| Claude Code | Installed | Installed | Asked first |
| Codex | Installed | Installed, asks once to be trusted | Asked when the first gives no answer |
| Other agents | Point them at `~/.agents/AGENTS.md` and `~/.agents/skills` | Not connected | Uses one of the two above |

The guard reads commands that go through an agent. It does not see what you type yourself, and shell commands can still read `.env` files. It is no replacement for a sandbox.

## Development

```sh
git config core.hooksPath .githooks
python3 -m unittest discover -s tests
```

What gets installed lives in `home/`. `limits.toml` caps the size of every file, so the setup stays small. Raising a cap takes a pull request of its own.

## License

[MIT](LICENSE.md)
