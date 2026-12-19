# ai-context

ai-context gives AI coding agents one set of working rules, and stops them from opening a pull request until they have shown that the change works.

It is for developers who let agents commit, push and open pull requests, and want to read results, not watch every step. Install it once per computer for every project.

This is what an agent sees when it tries to skip the proof:

```text
$ gh pr create --draft
deny: This commit has no passing final check.
      Run: python3 ~/.agents/tools/final_check.py <evidence folder>
      (prove-change says what goes in it).
```

To pass, the agent runs the change and saves what happened. The agent then starts fresh subagents that look for bugs and compare the evidence with your request. Another one tries each finding, and only a real problem stops the change. The result counts for one commit.

## What you get

- **Rules:** one page on scope, proof, Git and when to ask you.
- **Skills:** thirteen short guides, for planning, testing, writing documentation and reviewing, loaded when needed. `draft-pr` overrides an Amp workspace skill.
- **A guard:** it refuses commands that destroy work, skip Git hooks or leak secrets. It asks before a release or a GitHub comment or review, and refuses a merge without a passing final check, green checks and ticked boxes, or above `L1`.
- **Style checks:** your formatters, your linters and a set of house rules check the lines that each commit changes.
- **A live view:** in a terminal with panes (Rex for now), you can watch tests and servers run.
- **Jobs:** read-only runs that sort new work, check production or write a short brief. You start or schedule them yourself.

## Install

You need Git, Python 3.12 or newer as `python3`, and a [coding agent that fits](#which-agents-work). Pull requests also need `gh`, signed in.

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
| `risk` | From `L0` (a summary) to `L3` (you decide). `category <name> L1 <repository glob> [path globs]`: each file takes the first that fits, else `L2`; the change, its highest. `trigger <name> L3 path\|line <pattern> [-- follow-up]` raises it. Then the rules for every repository, from `home/tools/risk.toml` here |
| `merge-allowed` | Repositories where finished `L0` and `L1` work merges without asking |
| `release` | What releases a repository: `auto` (a merge) or `tag` |
| `public-denylist` | Patterns that must never reach a public repository. To cover pushes you type, run `python3 ~/.agents/tools/leaks.py "$1"` in a `pre-push` hook |
| `style-check` | `camel-case-constants <repository glob>`, for camelCase script constants. `allow-name <word> <repository glob>`, for a generic word that names its domain |
| `sources` | Where the jobs look. The first job writes it |
| `<skill name>` | Your own rules, which win over that skill |

To run a job, use `python3 ~/.agents/tools/run_job.py` with `brief`, `production-check` or `new-work`.

## Which agents work

Everything goes to `~/.agents`. `home/tools/agents.toml` lists what each supported agent needs besides that, such as the settings that turn on the guard. To add an agent, add an entry, its settings file and a size cap. Some agents keep the guard off until you trust it once.

Any other agent gets the rules and skills only. If it doesn't read `~/.agents`, point it at `AGENTS.md` and `skills` in there. The review needs an agent that can start subagents, and the jobs need one of the agents in `home/tools/headless.py`.

## Know the limits

- The guard sees only commands that go through an agent. It is not a sandbox, and a script can still do what the guard would refuse.
- The rules are opinionated. They come from one developer's way of working, with small pull requests on GitHub.

## Contributing

Everything that gets installed is in `home/`. Run the tests with `python3 -m tests`. To check file sizes on each commit, run `git config core.hooksPath .githooks`. Each file has a size cap in `limits.toml`, so that every file stays quick to read. Split a file that outgrows its cap, or raise the cap in a pull request of its own.

## License

[MIT](LICENSE.md)
