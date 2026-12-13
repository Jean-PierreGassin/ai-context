# ai-context

ai-context gives AI coding agents one set of working rules, and stops them from opening a pull request until they have shown that the change works.

It is for developers who let agents commit, push and open pull requests, and who want to read results instead of watching every step. You install it once per computer, and every project uses it.

This is what an agent sees when it tries to skip the proof:

```text
$ gh pr create --draft
deny: This commit has no passing final check.
      Run: python3 ~/.agents/tools/final_check.py <evidence folder>
      (prove-change says what goes in it).
```

To pass, the agent runs the change for real and saves what happened. Other model sessions, which did not write the code, then look for bugs and compare the evidence with your request. One more session has to reproduce what they found, and only a real problem stops the change. The result counts for that one commit.

## What you get

- **Rules:** one page on scope, proof, Git and when to ask you.
- **Skills:** twelve short guides, for work such as planning, testing, writing documentation and reviewing. An agent loads one when it needs it.
- **A guard:** it refuses commands that destroy work, skip Git hooks or leak secrets. It asks before a release, a force push, a push to the main branch, a GitHub comment or review, printing a `.env` file, or a merge you have not allowed.
- **Style checks:** your formatters, your linters and a set of house rules check the lines that each commit changes.
- **A live view:** in a terminal with panes (Rex for now), you can watch tests and servers run.
- **Jobs:** read-only runs that sort new work, check production or write a short brief. You start or schedule them yourself.

## Install

You need Git, Python 3.12 or newer as `python3`, and an agent from the [list below](#supported-agents). Pull requests also need `gh`, signed in.

```sh
git clone https://github.com/Jean-PierreGassin/ai-context.git
cd ai-context
python3 install.py install
```

Start a new agent session in any project. The rules, skills and guard are active.

The installer keeps your model, plugins and other settings. If you already set an option that it needs, such as the sandbox or approval mode, its value replaces yours until you uninstall. It also lets the final check run without asking you.

To undo the last install, run `python3 install.py rollback`. To remove it and get your own values back, run `python3 install.py uninstall`.

## Fit it to your projects

It works without settings: finished work then waits for you as a draft pull request, and nothing is merged or released. To change that, add files to `~/.config/agents`. An install never touches them.

| File | What it decides |
|---|---|
| `verify/<owner>-<name>.md` | How to run and check a project. The first agent to work it out writes it |
| `commit` | What runs on a commit: `format` or `lint`, a repository glob, a path glob, then a command with `$FILES` |
| `risk` | How much you want to see, from `L0` (a summary) to `L3` (you decide). `category <name> L1 <repository glob> [path globs]`: the first match counts. `trigger <name> L3 path\|line <pattern> [-- follow-up]` can raise it |
| `merge-allowed` | Repositories where finished `L0` and `L1` work merges without asking |
| `release` | What releases a repository: `auto` (a merge) or `tag` |
| `public-denylist` | Patterns that must never reach a public repository. To cover pushes you type, run `python3 ~/.agents/tools/leaks.py "$1"` in a `pre-push` hook |
| `style-check` | `camel-case-constants <repository glob>`, for camelCase script constants |
| `sources` | Where the jobs look. The first job writes it |
| `<skill name>` | Your own rules, which win over that skill |

To run a job, use `python3 ~/.agents/tools/run_job.py` with `brief`, `production-check` or `new-work`.

## Supported agents

| Agent | Rules and skills | Guard | Reviews changes |
|---|---|---|---|
| Claude Code | Yes | Yes | First choice |
| Codex | Yes | Yes, after you trust it once | If the first gives no answer |
| Others | Point them at `~/.agents/AGENTS.md` and `~/.agents/skills` | No | No |

The rules and skills are plain Markdown, so any agent that reads `AGENTS.md` and `SKILL.md` files can follow them. Without the guard, nothing enforces them.

## Know the limits

- The review sends your diff and evidence to the reviewing agent's provider, which may not be the one you work with.
- The guard sees only commands that go through an agent. It is not a sandbox, and a script or a redirect can still read a `.env` file.
- The rules are opinionated. They come from one developer's way of working, with small pull requests on GitHub.

## Contributing

Everything that gets installed is in `home/`. Run the tests with `python3 -m unittest discover -s tests`. To check file sizes on each commit, run `git config core.hooksPath .githooks`. Each file has a size cap in `limits.toml`, so that every file stays quick to read. Split a file that outgrows its cap, or raise the cap in a pull request of its own.

## License

[MIT](LICENSE.md)
