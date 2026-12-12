# ai-context

Shared working rules, skills and automated checks for AI coding agents, installed once per machine and used in every project.

Coding agents are quick to say a change is done. This project makes them show it: each change is run for real, judged by an independent reviewer, and held back from a pull request until that exact commit passes. The same setup works on a personal or a work machine, because everything specific to a machine or a project stays outside this repository.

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

The installer adds to your existing settings and keeps your model and plugins. `python3 install.py rollback` undoes the last install, and `python3 install.py uninstall` removes everything it added.

## How it works

```text
write code -> commit -> prove the change -> draft pull request -> watch it
                |              |
     style checks run    real run, evidence,
     on changed lines    independent review
```

The reviewer is a separate model session, so the diff and the evidence are sent to your agent's provider. With no settings at all, work ends as a draft pull request for you to read. Nothing is merged or released.

## Configuration

Settings are optional files in `~/.config/agents`. An install never changes them.

| File | Purpose |
|---|---|
| `verify/<owner>-<name>.md` | How to run and check a project, written the first time an agent works it out |
| `commit` | Formatters and linters to run, by repository and path |
| `risk` | Which changes need your attention, from L0 (none) to L3 (your decision) |
| `merge-allowed` | Repositories where finished, low-risk work is merged without asking |
| `release` | Whether a merge or a tag releases each repository |
| `public-denylist` | Patterns that must never reach a public repository |
| `style-check` | Repositories that name script constants in camelCase |
| `sources` | Where the jobs look for work and errors |
| `<skill name>` | Local rules that override that skill |

Run a job with `python3 ~/.agents/tools/run_job.py brief`, `production-check` or `new-work`. None runs on its own: add the command to a scheduler if you want that.

## Compatibility

Rules and skills are plain Markdown in the open `AGENTS.md` and `SKILL.md` formats, and the checks are command-line Python.

| Agent | Rules and skills | Guard | Final check reviewer |
|---|---|---|---|
| Claude Code | Installed | Installed | Yes |
| Codex | Installed | Installed, asks once to be trusted | Yes |
| Other agents | Point them at `~/.agents/AGENTS.md` and `~/.agents/skills` | Not connected | Uses one of the two above |

The guard reads commands that go through an agent. It does not see what you type yourself, and it is no replacement for a sandbox.

## Development

```sh
git config core.hooksPath .githooks
python3 -m unittest discover -s tests
```

What gets installed lives in `home/`. `limits.toml` caps the size of every file, so the setup stays small. Raising a cap takes a pull request of its own.

## License

[MIT](LICENSE.md)
