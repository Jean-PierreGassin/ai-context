# ai-context

ai-context gives AI coding agents one set of working rules, and stops them from opening a pull request until they have shown that the change works.

It is for developers who let agents commit, push and open pull requests and want to read results. Install it once per computer.

An agent that skips the proof sees:

```text
$ gh pr create --draft
deny: This commit has no passing final check.
      Run: python3 ~/.agents/tools/final_check.py <evidence folder>
      (prove-change says what goes in it).
```

To pass, the agent runs the change and saves what happened. Fresh subagents look for bugs and compare it with your request; only a confirmed problem stops the change.

## What you get

- **Rules:** one page on scope, proof, Git and when to ask you.
- **Skills:** thirteen short guides, for planning, testing, documentation and review. `draft-pr` overrides an Amp workspace skill.
- **A guard:** it refuses commands that destroy work, skip Git hooks or leak secrets. It asks before a trunk or force push, release, comment, review or merge, and merges only proven, green work.
- **Style checks:** house rules and the project's linters for PHP, Python, TS/JS/Vue, Go, Rust, shell and Terraform check added lines: fast ones per edit and commit, slow ones like phpstan on push, all at turn end. `eng.py` has `explain`, `check`, `fix` and `doctor`.
- **A live view:** watch tests and servers run in a terminal with panes (Rex).
- **Jobs:** read-only runs that sort new work, check production or write a brief.

## Install

You need Git, Python 3.12 or newer as `python3`, and a [coding agent that fits](#which-agents-work). Pull requests also need `gh`, signed in.

```sh
git clone --branch stable https://github.com/Jean-PierreGassin/ai-context.git
cd ai-context
python3 install.py install
```

It also installs Git commit and push hooks and the pinned linters. Start a new agent session: everything is on.

It keeps your other settings; an option it needs, such as the approval mode, replaces yours until you uninstall.

To update: `git fetch -f --tags && git checkout stable`, then install. To undo an install, run `python3 install.py rollback`. To remove it and get your own values back, run `python3 install.py uninstall`.

## Fit it to your projects

Without settings, finished work waits as a draft pull request, and nothing is merged or released. To change that, add files to `~/.config/agents`. An install never touches them.

| File | What it decides |
|---|---|
| `verify/<owner>-<name>.md` | How to run and check a project. The first agent to find out writes it |
| `commit` | Checks beyond the built-in ones: `format` or `lint`, a repository glob, path globs (`a,b`), then a command with `$FILES` |
| `policy.toml` | `[repos."<glob>"]`: `mode` `enforce` or `observe`, tools to `observe` or `off`. Default: every repo enforces |
| `risk` | `L0` (a summary) to `L3` (you decide). `category <name> L1 <repository glob> [path globs]`: per file, the first fit, else `L2`; the change takes the highest. `trigger <name> L3 path\|line <pattern> [-- follow-up]` raises it |
| `merge-allowed` | Repositories where finished `L0` and `L1` work merges without asking |
| `full-send` | Where green work merges or hits trunk, no final check or yes |
| `release` | What releases a repository: `auto` (a merge) or `tag` |
| `public-denylist` | Patterns that must never reach a public repository. To cover pushes you type, run `python3 ~/.agents/tools/leaks.py "$1"` in a `pre-push` hook |
| `style-check` | `camel-case-constants <repository glob>`, for camelCase script constants. `allow-name <word> <repository glob>`, for a generic word that names its domain |
| `sources` | Where the jobs look. The first job writes it |
| `<skill name>` | Your own rules, which win over that skill |

Run `python3 ~/.agents/tools/run_job.py` with `brief`, `production-check` or `new-work` (Amp: see `--help`).

## Which agents work

Everything goes to `~/.agents`. `home/tools/agents.toml` lists what each supported agent needs besides that, such as the settings that turn on the guard. To add one, add an entry, its settings file and a size cap. Some agents keep the guard off until you trust it once.

Any other agent gets the rules and skills only. If it doesn't read `~/.agents`, point it at `AGENTS.md` and `skills` in there. The review needs an agent that can start subagents, and jobs need Amp or an agent in `home/tools/headless.py`.

## Know the limits

- The guard sees only an agent's commands. It is not a sandbox: a script can still do what it would refuse.
- The rules come from one developer's way of working, with small pull requests on GitHub.

## Contributing

Everything that gets installed is in `home/`. Run the tests with `python3 -m tests`. To check file sizes on each commit, run `git config core.hooksPath .githooks`. Each file has a size cap in `limits.toml`. Split a file that outgrows its cap, or raise the cap in a pull request of its own.

## License

[MIT](LICENSE.md)
