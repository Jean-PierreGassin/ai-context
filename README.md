# AI Context

`ai-context` installs shared instructions, skills, hooks and safety settings for coding agents, using open formats: `AGENTS.md`, `.agents/skills/`, and `.claude/` and `.codex/` for agent-specific files. Install it globally or per project.

## Requirements

- macOS, Linux, WSL, or Git Bash (no native PowerShell)
- Bash 3.2+, Python 3.11+, `jq`
- Optional: [Task](https://taskfile.dev/docs/installation), [Gum](https://github.com/charmbracelet/gum#installation), [PyYAML](https://pypi.org/project/PyYAML/) (`write-pr` review gates)

Reviews open in [Plannotator](https://plannotator.ai) on request.

## Install

```bash
git clone https://github.com/Jean-PierreGassin/ai-context.git "$HOME/.local/share/ai-context"
mkdir -p "$HOME/.local/bin"
printf '%s\n' '#!/usr/bin/env bash' 'exec "$HOME/.local/share/ai-context/bin/ai-context" "$@"' > "$HOME/.local/bin/ai-context"
chmod +x "$HOME/.local/bin/ai-context"
```

Add `~/.local/bin` to your path (persist it in `~/.zshrc` or `~/.bashrc`), then verify:

```bash
export PATH="$HOME/.local/bin:$PATH"
ai-context --help
```

## Usage

```bash
ai-context install                      # current project
ai-context install --global             # all projects
ai-context install --dry-run --verbose  # preview every affected path
```

| Option             | Purpose                                               |
|--------------------|-------------------------------------------------------|
| `--global`         | Target global configuration                           |
| `--dry-run`        | Preview changes without applying them                 |
| `--verbose`        | List every affected path                              |
| `--no-interaction` | Apply without prompting                               |
| `--force`          | Replace changed managed files outside packaged skills |
| `--replace-config` | Replace complete Claude and Codex configuration files |

The installer merges Claude and Codex configuration. Settings it manages take its values; other settings and hooks are kept unless you pass `--replace-config`.

Claude may push and open pull requests without a prompt. In an interactive session `gh pr merge` goes through the normal permission flow, where auto mode judges whether you asked for the merge; the `merge-gate` hook covers runs with no one present. Permission lists are merged: entries you added stay, and an entry the installer added before is removed once it no longer ships one, so upgrading drops the earlier `gh pr merge` allow and ask entries. The install state records which entries the installer added; a first install owns none, so it removes nothing. Python bytecode (`__pycache__`, `*.pyc`) is never installed, the installed hooks and checks keep theirs under `${XDG_CACHE_HOME:-$HOME/.cache}/agent-hooks`, and an install quietly removes any `__pycache__` folder left in the folders it manages.

Later installs update packaged skill files and remove only stale files it previously installed. Unmanaged files are kept. Every install and rollback saves the previous state.

## Hooks

Rules a machine can check run as hooks. Rules that need judgement are plain-English instructions in `AGENTS.md`. More hooks:

- `migration-generator` refuses a hand-written Laravel migration and points to `php artisan make:migration`.
- `public-repo-guard` keeps private terms out of public repositories. Before `git push`, `gh pr create|edit|comment`, `gh issue create`, `gh release create|edit` or `gh gist create`, it asks `gh repo view` whether the target is public (cached for a day; private and internal repositories pass unchecked, an unknown one is checked). It then scans the pushed commits' added lines, messages, new file names and branch names, or the title, body and body file, and refuses with each match's location. The terms live in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/public-denylist`, one case-insensitive Python regular expression per line, `#` for comments. Without that file it allows everything and says so once per session.
- `block-sed-in-place` refuses `sed -i` in any form (`-i ''`, `-i.bak`, `-I`, `--in-place`, combined flags, through `xargs`, `find -exec` or `sh -c`) and points to Edit or Write. In-place `sed` differs between GNU and BSD, and the edit tools keep every change visible. It only reads the command and never runs anything; read-only `sed` is allowed.
- `broad-delete` refuses a recursive delete (`rm -r`, `rm` fed by `xargs`, `find -delete` or `find -exec rm`) whose target holds a glob, a variable or a command substitution, or resolves to a directory a session shares: home, the temporary root, the root of the repository it works in, a `worktrees` folder or a `scratchpad`. Explicit paths inside them stay allowed, and so does a variable written `"${name:?}"`, so a `mktemp` folder is deleted with `rm -rf "${tmp:?}"`. Commands inside `sh -c` are checked too, and a quoted `'>'` counts as an operand, not a redirect.
- `block-rex-new` refuses an agent's `rex new` or `rex session new` that starts `claude` or `codex` after `--` (also through `cd`, wrappers such as `env`, `timeout` and `nice`, and `sh -c`) when its `-c` folder, or the working directory, has an area. It points to `agent-tab.py`, so agents share the area's session instead of opening one per task. Other commands (`rex new dev -- npm run dev`), sessions on another server (`-S` or `--server` anywhere before `--`) and folders with no area are allowed; a `-c` folder it cannot resolve counts as the working directory. Your own commands never pass through it.
- `merge-gate` denies merges in headless runs (`claude -p`, the SDK or MCP), where no one is present to approve them: `gh pr merge` (also as `gh pr -R owner/repo merge`), a `PUT` to `gh api .../pulls/N/merge` or a full `https://` API URL, a `POST` to `repos/owner/repo/merges`, a GraphQL `mergePullRequest` or `enablePullRequestAutoMerge`, and a `git push` that moves the repository's default branch (a refspec, `--delete`, `--all`, or a bare push that `@{push}` and `push.default` send there; `--tags` alone and `--dry-run` pass), also behind wrappers such as `env`, `timeout` or `sh -c`. The default branch comes from the remote's `HEAD`, or from `gh repo view` when that is not set; a push is denied when neither resolves it. A repository listed in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/merge-allowed`, one `owner/repo` per line, is exempt; the repository comes from `-R`, `GH_REPO`, a pull request URL, the API path or gh's default repository for the folder (`gh repo set-default`, including a fork's parent). Interactive sessions are left to the permission flow.
- `release-gate` makes every production release a question for you in chat, even after a merge you approved, without a permission prompt.
  - Only one command can be allowed: `python3 <path to watch-pr/scripts/release.py> <owner/repo> <sha>`, on its own, with a SHA of 7 to 40 hex characters and no options, environment assignments, wrappers, redirects, substitutions or other commands. Any other command that names the script (`uv run`, another case, a glob, `python3 -` reading it, a copy, `runpy`) is denied with that exact form; reading it with `cat`, `git` or `grep` is left alone.
  - For a repository with no line in the release settings below, a line of kind `auto`, or a line without `approve=`, the canonical command is always denied, and the denial says there is nothing to ask: no release configured, deploys on merge, or a line to fix.
  - Otherwise the canonical command is denied, with the sentence to ask, until the transcript shows your yes: Claude's last reply before your newest message ends with `Release <owner/repo> at <sha> to production?`, where the repository may also be given without its owner and may be followed by `#<N>`, then a quoted title or commit subject; with `#<N>` the `at <sha>` may be left out, and the gate then asks `gh api` for that pull request's merge commit (none if it is unmerged or the call fails) and compares it instead, its only copy of that sentence and with nothing after it, with the same repository and a SHA that matches the command's to at least 7 characters, and your newest message is a plain yes, made only of `yes`, `go`, `release`, `deploy`, `ship`, `approved` and the like, a few fillers such as `please`, `ahead` or `now`, and the repository or commit, with no question mark.
  - Only messages marked as typed by a human count, including one typed while Claude works or sent with a pasted image (its text must be the yes). Headless prompts, compaction summaries, hook feedback, task notifications and other agents' messages never do. A newer typed message, or pressing Esc, replaces the yes; anything else neither approves nor voids it. Each yes allows one release: its id is recorded in `${XDG_STATE_HOME:-$HOME/.local/state}/agents/release-gate/used`, and a release.py run already in the transcript after it also uses it up.
  - It checks commands run with the Bash, Monitor and PowerShell tools.
  - It denies raw CI approvals written out in the command: `circleci api` on an `approve` path, and `curl`, `wget` or HTTPie to a CircleCI `.../approve` endpoint (v1.1 or v2), quoted, escaped, split across lines, held in a variable set in the same command, inside backticks or `$(...)`, in chains and in `sh -c`. A path piped through `xargs` or stdin, read from a file or sent from another program is not seen. It also denies `circleci deploy`, `circleci workflow rerun`, reruns and retries through the API, and `circleci mcp`. If the guard cannot run, it denies. It runs in Claude Code only.
  - `release.py <owner/repo> <sha>` releases only with a line in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/release`, one per repository: `<owner/repo> <provider> approve=<job> [never=<job>...]`, with `#` comments, for example `example/app circleci approve=deploy never=deploy-staging`. A repository whose merge to the default branch deploys it gets `<owner/repo> auto`, with no options, and release.py refuses it as having nothing to release. After a merge the skill runs `watch-pr/scripts/after-merge.py <owner/repo> <sha>`, which reads these settings and prints the line Claude ends its reply with. For a listed repository it names the change with `gh api`: the merged pull request whose merge commit is that SHA (`#<N> "<title>"`), else the commit's subject, else nothing, with the reason on stderr, always in full. The line uses the repository name without its owner: the release question for a provider line, such as `Release app #12 "Add the refund screen" to production?` (the SHA is kept only when no pull request is found), `app #12 "Add the refund screen" ships on merge; nothing to release.` for `auto`, or `No release configured for app.` without a line; a malformed line or unknown provider is refused with exit 1. To release, release.py checks with `gh api` that the commit is on the default branch, finds the workflows from the commit's statuses or check runs, and keeps those whose pipeline ran on the default branch at that SHA. If any has the `approve=` job approved, it reports the release as done and approves nothing; otherwise it approves that job in the newest workflow, only when it is on hold there and no other workflow is as new. It then prints each state change of the jobs downstream of it and a final result (exit 1 on a failure, another hold or after an hour). A job that is missing or listed under `never=` is refused. CircleCI is the only provider and runs through `circleci api` with your `circleci auth login`; `CIRCLE*TOKEN` variables are dropped and no token file is read.
- `review-trigger` answers `allow` for a lone `gh pr comment [number or URL] [-R owner/repo] --body '<trigger>'` whose body is exactly a review-request line from `${XDG_CONFIG_HOME:-$HOME/.config}/agents/review-triggers` (one per line, `#` for comments; `@coderabbitai review` and `@coderabbitai full review` without the file), so agents can request automated reviews. Every other `gh pr comment` it can see gets `ask`, because free text posted as you needs your approval (a headless run denies it): a direct call, one in a chain, `$(...)` or backticks, behind the known wrappers (`env`, `command`, `timeout`, `nice`, `xargs`, `stdbuf`, `caffeinate` and the like), inside `sh -c` or `bash -c`, `eval` or a heredoc, but not one run through `find -exec`, `parallel`, `watch`, `fish -c` or similar. It replaces the `Bash(gh pr comment *)` ask rule, which a hook's `allow` cannot override, and an upgrade removes that rule. If the check fails it still asks, and a timeout blocks the command.
- `explain-tool-errors` adds one line after a failed shell command whose output shows a BSD flag given to a GNU tool: `stat -f` formats and `cp -c`. Each hint comes once per session and agent.
- `keep-cwd` refuses `git worktree remove`, `rm -r` or the `use-worktrees` skill's `safe-remove.sh` when the directory removed holds the session's working directory, since every later command in the session would then fail. Paths are resolved, symlinks included, and Claude is told to `cd` out in a separate command first.
- `missing-module` answers a Python command that fails with `ModuleNotFoundError` with a one-off run that leaves the shared interpreter alone: `uv run --with <package> python ...` when `uv` is installed, a throwaway virtual environment otherwise. It knows the package for common modules whose import name differs, such as `PIL` (`pillow`) and `yaml` (`pyyaml`), and stays silent when the Python ran in a container or under a test runner.
- `shell-reads` quietly records the Git-tracked files Claude reads with `cat`, `head`, `tail`, `nl` or `sed` without `-i`. Only when an Edit or Write of one of them then fails because Claude Code saw no Read does it explain that the shell read does not count, once per file a session (once per subagent). Reading a file without editing it says nothing. A shell prefilter keeps Python off most commands.
- `watch-pr` tells Claude to keep watching a pull request with the `watch-pr` skill after it opens one with `gh pr create`, marks one ready with `gh pr ready`, or pushes a branch whose pull request is open. A push counts only once the remote-tracking branch matches the pushed commit, so a rejected push, a tag push or a deletion says nothing. It asks `gh pr view` only after a push, gives it 3 seconds, and stays silent when `gh` is missing or signed out.
  - The skill watches with `scripts/watch-prs.py`, which polls every PR given with one `gh api graphql` call each, plus one per further page of checks or threads, backing off from 30 seconds to 5 minutes, and exits at the first event. It saves what it saw after every poll, keyed by PR and Claude Code session (`--state-key` overrides), so a restart reports what arrived in between (`--reset` starts fresh). A failed check run is reported once per run, so a re-run that fails again is new; a conflict once per head commit; a merge or close once, after which later runs skip that PR and exit with `nothing left to watch` when none is left. A comment or review is new only when unseen and created after the last poll, or, for a bot's, edited after it. On a PR the signed-in `gh` user authored, it resolves a bot's review thread itself, with no reply, when every comment in it is by that bot, it was opened on a commit before the head, and the same bot's summary says it reviewed the head with no actionable comments while no review of the head has findings; it then reads the PR again and reopens any such thread that got a new comment meanwhile. Every failed check counts, required or not. Reviewer acknowledgements, rate-limit replies, summary refreshes, usage-limit notices and preview-deploy comments are not events, nor any bot comment matching a `noise <regex>` line in the config file below; a review with actionable findings, failed pre-merge checks or inline comments is. `--until-green` waits until the required checks the base branch names are present, or for one poll interval after checks first register on a new head. Check names matching a glob in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/watch-pr`, one per line, never block or count; pending approval jobs, and a workflow waiting on one, count as settled. With `--request-review` it posts the first line of `review-triggers` itself on a Draft, once per head commit, and once more after a rate-limit reply's wait; a Ready PR is left to the reviewer, which reviews it on its own. A post that times out is retried once when no trigger from you shows up on the PR. It never posts anything else, and records its state in `${XDG_STATE_HOME:-$HOME/.local/state}/agents/watch-pr/`.
- `session-name` names each interactive Claude session once, as `<TICKET-KEY> - <Area> - <what it does>`, or `<Area> - <Kind> - <what it does>` without a ticket. Headless and SDK runs (`claude -p`, `CLAUDE_CODE_ENTRYPOINT` `sdk-*` or `mcp`) are skipped.
  - Until the session is named it asks Claude at each prompt, at most three times, and again after compaction, to name it when a request identifies the work. Claude runs the `session-name.sh set` command the ask gives it, with the path, session id and name quoted for the shell.
  - A name has exactly three parts separated by ` - `, on one line, none empty or with extra spaces. The area (the second part after a ticket key such as `ABC-140`, otherwise the first) starts with a capital letter and contains no `/` and is not a lowercase-hyphen slug. The kind is exactly `Bug fix`, `Feature`, `Refactor`, `Chore`, `Docs`, `Review`, `Investigation` or `Spike`, and the ask says what each means; a name with a ticket key has no kind. A refused name is asked for once more; a second refusal leaves the session unnamed.
  - A session is named once: a stored name, a title the user set (a `custom-title` record in the transcript) or a background job the user named is never renamed.
  - The Claude Code title is set at the next prompt, the only point a hook can set it. The next prompt checks the transcript for it and retries once. If it still does not show, the next prompt says so once, with the `/rename` command to set it by hand. The hook never writes Claude Code's own job state files.
  - Inside the Rex terminal multiplexer the tab carries the task and the session the area. It always names its own tab `<Kind> - <what it does>` (`<TICKET-KEY> - <what it does>` with a ticket). It labels the Rex session with the repository's area only while the session still has the label Rex generated for it, such as `calm-reef`: Rex's saved session snapshot marks that label as its default (`label_is_default`), and the hook reads it read-only. A label someone chose, at `rex new` or by renaming, is never replaced, even one that looks generated. When the snapshot cannot be read, or has not caught up with a rename, the label stays as well. Several agent tabs in one repository share one area session: when another Rex session already carries the area, the tab moves into it instead, and the session it left is closed only when Rex lists it with no tabs; the reply says whether it closed or stayed open. Only the session that started interactively in that terminal, while no other live session owns it, touches Rex, so a `claude -p` or background job that inherits `REX_BLOCK` leaves the labels alone. Rex keeps these labels: terminal titles Claude Code sets do not change them.
  - The area is the first match in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/session-name`, one area per line, optionally followed by `:` and path globs matched against the repository's main checkout, so its worktrees share its area. With no matching glob it is the main checkout's folder name with each word capitalised (`order-book` becomes `Order-Book`). The ask tells Claude the area. A Rex session carries an area when its label matches it ignoring case.
  - Outside a repository the ask lists the areas in the file. When the name's area matches one, ignoring case, the tab moves into the Rex session carrying it, or into a new session labelled with it, and later directory changes leave it there. Any other name only names the tab.
  - A session started outside any repository, such as a task launched from the folder that holds them, takes the area of the first repository Claude changes directory into (the `CwdChanged` event): its tab moves into the Rex session carrying that area, or into a new session labelled with it when none does, and the session it left is closed when Rex lists it with no tabs. Later directory changes leave the tab where it is, and a session started in a repository never moves on a directory change. The ask then names that area.

```text
Website: ~/code/website ~/code/website-*
Storefront: */storefront
Tooling
```

The `dispatch-session` skill opens each agent as a tab of its area's Rex session with `python3 ~/.agents/skills/dispatch-session/scripts/agent-tab.py <dir> <label> -- <command>`. It resolves the area for the folder, picks the newest session labelled with it, ignoring case, or creates one, opens the tab there without taking focus, and prints the session and window ids. A folder with no area gets a new session labelled with the tab's label.

The installer turns off Rex's own session naming, which asks for lowercase-hyphen labels, by adding `--feature-session-naming=false` to Rex's Claude and Codex `SessionStart` hooks and its skill stubs in `.claude/skills/rex` and `.agents/skills/rex`, as `rex skill setup --session-naming=false` would. Rollback undoes each of these only while it still holds what the install wrote, and names any it leaves. A project install leaves out the `session-name` hook, and says so, while Rex in your home directory still asks for its own names; `ai-context install --global` turns that off.

Long Claude sessions compact automatically: the installer turns auto-compact on with a 400k-token window. A per-model `autoCompactWindow` in `modelSettings` still overrides it for that model.

Posting for you always asks first, in every permission mode: PR and issue comments, PR reviews, reviewer requests (`gh pr edit --add-reviewer` and `gh api` writes to `comments`, `reviews` or `requested_reviewers`) and Slack send, draft and schedule tools. `gh api` reads of those paths do not ask, and GraphQL mutations are not covered.

Claude's agent view and background sessions are off (`disableAgentView`). Subagents are unaffected. Code Mode is off: an install removes the `CLAUDE_CODE_EXPERIMENTAL_CODE_MODE` setting earlier releases added, unless you changed its value.

Installing over an earlier version removes the retired `ask-first`, `commit-gate`, `context-handoff` and `play-sound` hooks. A terminal that shows agent status, or a Claude notification channel, replaces `play-sound`. A retired file you changed is left in place.

### Hook health

A hook that fails does not stop the agent, so a check that crashed would otherwise just not run. Every hook logs each run as one JSON line in `${XDG_STATE_HOME:-$HOME/.local/state}/agents/hook-health/runs.jsonl`: time, hook, session, repository, duration and outcome (`pass`, `findings`, `blocked`, `skipped` when the command or file was not one it checks, `crashed` with the exception type or exit status, or `timed out`). A `verify-changes turn` run also logs the milliseconds each stage took (`stages`: configured checks, background, style, completion), so a slow stop shows which part was slow. The hooks that run checks rotate the log at 5 MB and keep one previous file. Nothing is written to the repository.

- A crash in a Python hook is reported once per session per hook to you and, except at the end of a turn where it would start another, to the agent ("the watch-pr check crashed (KeyError); it did not run"), without blocking work. `migration-generator` is a short shell script: a crash is logged with its exit status, and the write goes ahead.
- `block-no-verify` is a guard, so it fails closed: input it cannot read is denied with the reason, and `onFailure: block` denies the command when the hook cannot run or times out.
- A Python hook run that was stopped before it finished, usually at its timeout, is reported once by the next hook run in the same session. A run left by another session is kept for that session, and logged as timed out without a report after a day.
- Without `python3`, `verify-changes` and `watch-pr` say on each run that they did not run.
- `ai-context hooks status` summarises the last day and week: runs, skips, crashes, timeouts, blocks, findings, median and 95th percentile duration, and any hook configured in the global or project Claude settings that has not run. A hook with an `if` condition, such as `migration-generator`, is listed separately, since no runs can be normal for it.

## Change checks

The `verify-changes` hook runs checks on files an agent changes. The bundled [style check](#style-check) and its [personal linters](#personal-linters) are always on. Add your own in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/verify-changes`:

```text
env . "$HOME/.config/my-env.sh"
edit * *.py ruff check $FILES
format my-app src/*.ts npx prettier --write $FILES
turn my-app src/*.ts npx eslint $FILES
handoff my-app * npx tsc --noEmit
```

Each check line is `<phase> <repository> <path glob> <command>`:

- `edit` runs after every edit or write, on that file. Keep it to about a second
- `format` runs a formatter when the agent finishes a turn, before the `turn` checks and on the same files. It fixes instead of blocking: the files it changed are named in one line. Only a formatter that exits non-zero blocks, as a `turn` check would. Keep linters out of it
- `turn` runs once when the agent finishes a turn, on every file changed since the last clean run. Each check gets 150 seconds
- `handoff` runs when the agent calls `verify-changes.sh handoff`, on every file changed since the branch left trunk. Put slow checks here: each gets 10 minutes
- `<repository>` is the origin repository's name, or `*` for any; `<path glob>` matches from the repository root
- `$FILES` expands to the matching files
- `$ADDED_LINES` names a file of `path:line` entries for each line the edit added (in `edit` checks) or the branch added since it left trunk, untracked files included (in `handoff` checks)
- `env` is an optional command run before each check, for example to load a toolchain

Commands run from the repository root. `edit` and `turn` checks run side by side, so a `turn` check must only read files; `format` and `handoff` checks run one at a time per repository. A missing command is skipped.

A failed check is reported to the agent once. A finding that names a `path:line` is remembered by its file, rule and line text, so moving the line, or a count in the finding changing (a function's length), does not report it again; rule codes, identifiers and versions still tell findings apart. A failed `turn` check blocks once; after one fix attempt it is shown to you instead. State is per session, and a subagent's edits are its own: they never fail its parent's configured `turn` checks. The bundled style check at the end of a turn covers repositories a subagent edited once that subagent has finished and has no background command still running, naming the repository when it is not the working directory's.

`edit` and `turn` checks you configure see only the agent's Edit and Write tool changes. `handoff` checks see every change on the branch, however it was made.

### Review findings caused by the change

The `code-reviewer` agent writes its findings as JSON and runs them through `review-code`'s `attribute-findings.py` before returning, so every review is attributed to the change whoever starts it. A finding is demoted only on positive evidence; when in doubt it stays a finding:

- **Finding:** its code is on a line the branch added, inside or next to a changed hunk, or was removed by the branch, or it is about the branch as a whole
- **Not caused by this change:** its code is unchanged, away from every change, and occurs as often in that file as at the merge base. Listed separately at `high` effort, dropped at `low`
- **Improvement:** its code is away from every change and occurs fewer times in that file than at the merge base. Noted, never reported as a finding

The report opens with `could_not_run`: dependency folders a tracked lockfile implies but the checkout lacks (`vendor/` for `composer.lock`, `node_modules/` for a JavaScript lockfile), and a pull request lookup that failed. A `confirmed` finding drops to `plausible`, marked `"downgraded": "no code evidence"`, unless its `snippet` is at or near the cited line in the head (a whole line when it is under 12 characters), it is the removed line, or its reproduction loads and fails on the head. With code evidence, it still drops, marked `"downgraded": "rule source not cited"`, unless its `rule_source` is `goal` or a `path:line` that exists (absolute, starting with `~` or an environment variable, or relative to the repository), so the caller can open the rule before relying on it.

When the head has a pull request (an open one for this branch, preferring the one whose head is this commit and otherwise one from this repository, or one given with `--pr`), `diff-context.py` lists its stack and its unresolved review threads with every reply. The stack walks down from this repository's branches, listing each branch's open pull requests or else its most recent closed or merged one, with its state, until the default branch or a merged one, and lists the open pull requests built on it, flagging a lookup that reaches 50 results. It saves them under `${XDG_STATE_HOME:-$HOME/.local/state}/agents/review-code/<head-sha>.json`, replacing the file whole. `attribute-findings.py` reads that file when it is for the same branch or the same `--pr`, so verdicts are checked against the threads the reviewer saw, fetches it when it is missing or unreadable, and lists under `unverified` every thread the reviewer gave no `holds`, `fixed` or `answered` verdict with a reason.

A finding with a test reproduction is rerun in head and base worktrees kept in a hidden folder next to the checkout (`.<checkout>.attribution-tmp`) and removed afterwards; without a writable folder there it stays unverified. It counts as not caused by the change only when base fails with the same failing tests and messages. A base that cannot load the test, or a test file new on the branch that the command names or would collect, leaves it unverified. The worktrees get copy-on-write clones of the checkout's ignored folders, such as dependencies, so a run never writes into the checkout. Where the filesystem cannot clone them, the reproduction is skipped and marked unverified.

### Recurring review findings

When a review catches a repeat mistake, `review-code` proposes a deterministic rule instead of a Markdown instruction: a project lint rule, then an `edit` check, then a `weakening` pattern. It adds the rule only once you approve.

### Style check

`~/.agents/checks/style-check.py` runs as an `edit` check, at the end of every turn and as a `handoff` check in every repository with no configuration. At the end of a turn it checks the lines added in the repositories of the session's working directory and edited files (a subagent's once it has finished), so edits made from the shell, by scripts or by hand are caught without a handoff:

- Lines come from the branch's diff against trunk (untracked files count fully, a moved file only its changed lines), limited to files changed since the session's first turn check, so a commit made during the session counts and lines merged in from trunk do not
- Without a trunk to compare against, the session's first turn check is the baseline
- The check is skipped when no tool ran since the last one, or when the branch's merge base and the content of its changed files are unchanged; a new modification time alone does not re-run it
- It blocks once per stop: a retried stop skips it, and findings past the first 15 come at the next stop

A line whose finding was already reported at a turn or a handoff is not checked again until it changes, and a turn does not repeat a finding an edit reported, so a finding kept on purpose blocks once. A moved file counts only its changed lines at handoff too. It judges only `$ADDED_LINES` and picks the rules for each file itself:

- Any file: a new file directly inside a `utils`, `services`, `common` or `helpers` folder
- PHP (`php-style-check.py`): line layout (a line counts as over 120 characters by its code alone, so string and heredoc text never trips it), Pest helpers or datasets added above a test, new files without `declare(strict_types=1)`, `forceFill`, `array_merge` into itself, a `??=` memo over a pipeline, `Throwable` parameters, more than two Actions injected into an Action, `Log::` calls in an Action's `execute()`, and, in tests, `Mockery::on`, `setTestNow`, hardcoded request paths and additions to `tests/TestCase.php`. Outside Blade views also ternaries, string concatenation with a variable, generic names (`$data`, `$result`, `$item`, `$value`, `$handler`, `$manager`), `bool` names without an `is`, `has`, `can`, `should`, `was` or `will` prefix, `final` on an Eloquent model, and single-line `in_array`/`array_search` calls without `strict: true` or `json_decode`/`json_encode` calls without `JSON_THROW_ON_ERROR`
- TypeScript, JavaScript, Vue, shell, YAML, TOML and Python (`script-style-check.py`): new comments (tool directives such as `eslint-disable` and `shellcheck` are allowed), an `if` without braces, `SCREAMING_SNAKE_CASE` constants in the repositories you list, more than one ternary on a line of a script or Vue binding, SFC `<style>` blocks, a new Vue file with `<template>` before `<script>`, and a new `.sh` or `.bash` file without `set -euo pipefail`
- Other source code (Rust, Go, Swift, Kotlin, Java, C#, C, C++, Objective-C, Scala, Dart, Groovy, Zig, Ruby, Perl, R, Elixir, Julia, PowerShell, Lua, Haskell, CSS, SCSS and Less): new comments, by each language's comment syntax, with tool directives such as `//go:build`, `nolint` and `rubocop` allowed. Generated files (`DO NOT EDIT` or `@generated` near the top, or names like `*.pb.go`) are skipped. The other rules above depend on a language's syntax, so they stay with their language
- Structure (`structure-style-check.py`), in PHP, TypeScript, JavaScript, Vue scripts, Python and the brace languages above:
  - An `else`, `elseif` or `else if` after branches that all end in `return`, `throw`, `continue`, `break` or `exit`. Shell and Ruby are checked for this rule too
  - A control block (`if`, loops, `switch`, `match`, `try`) nested more than 3 deep, reported once at the block that crosses the limit
  - A function the change adds or grows past 50 lines. Shell and Ruby functions are checked for this rule too
  - A bare number other than 0, 1 and 2. Numbers that are named are allowed: assigned to a variable or constant, a default, a named or keyword argument, an array key or a key's value. Constant definitions, rows of numbers, tests, config, migrations, seeders and factories are skipped
  - The limits fire on under 5% of the code accepted in recent months
- Other file types, such as prose, data and lockfiles, get only the folder rule

Where a [personal linter](#personal-linters) covers one of these rules for a file, the linter's finding replaces the regex one, with the same wording.

Each script also runs on its own with the same arguments. Checks are told their phase in `$VERIFY_CHANGES_PHASE` (`edit`, `turn` or `handoff`). To check constant casing in a repository, add a line naming its origin repository (globs work) to `${XDG_CONFIG_HOME:-$HOME/.config}/agents/style-check`:

```text
camel-case-constants my-frontend
strict new file without declare(strict_types=1)
```

A `strict` line names a rule by the start of its finding text. Its findings cannot be kept: each blocks one turn end (not a retried stop), and every handoff, until fixed. A recorded finding whose line is gone from the file is dropped without rerunning the style check, and a turn without edits checks the recorded findings without a rerun.

### Kept findings

The agent keeps any other finding by listing it under a `Kept findings` heading in its reply, one line per finding as `` `path:line`: why the rule does not apply ``. The hook records each reported finding with its rule, location and that reason in the session's state. When a reply hands off the work ("Done", "ready for review") while a reported finding is still in the code, that reply must list it, with the reasons given earlier shown in the request, or the turn is sent back once. A fixed finding drops out. `write-pr` carries the list into the PR body.

### Personal linters

The style check runs real linters as your own layer on top of each repository's checks. Configs and rules live in `~/.agents/linters/`; nothing is added to the repository. Each linter is looked up in the repository first, then on `PATH`. Failing both, the pinned version is installed once into the cache at the handoff check, never during an edit or a turn. Only findings on added lines are reported, in the style check's wording.

When the repository configures the linter, its configuration is used and only the personal rules are added, through a layered configuration written to the cache. The repository's ignores, excludes, per-file ignores, inline disables, baselines, parsers and plugins all apply; its own rules are not reported. Where the repository sets one of the personal rules itself (a threshold, or Ruff ignoring the same code), the personal setting wins in this run only.

| Files | Linter | Binary | Rules | Runs at |
| --- | --- | --- | --- | --- |
| PHP, not Blade | PHPStan with the rules in `phpstan/rules/`, on top of the repository's `phpstan.neon`, `phpstan.neon.dist` or `phpstan.dist.neon`; without one, the personal rules alone | `vendor/bin/phpstan`, `phpstan`, else the released `phpstan.phar`, checked against its SHA-256 and run with `php` | nesting, else after an exit, function length, unnamed literals, more than 3 returns, ternaries, concatenation, loose `in_array`/`array_search`, JSON without `JSON_THROW_ON_ERROR`, `final` models, counter methods on models | turn, handoff |
| TypeScript, JavaScript, Vue scripts | ESLint with the rules in `eslint/eslint.config.mjs`, on top of the nearest `eslint.config.*` from the file up to the repository root, run from that configuration's folder so its patterns match, with its own rules switched off | `node_modules/.bin/eslint` or `eslint` (ESLint 9 or later), else the pinned `eslint/package-lock.json` installed with `npm ci` | function length (`max-lines-per-function`), and own rules in `eslint/` for nesting (counted through callbacks), else after an exit, an `if` without braces and unnamed literals (with the regex rule's exclusions) | edit, turn, handoff |
| Python | Ruff with the repository's configuration and the personal codes added with `--extend-select` | `.venv/bin/ruff` or `ruff`, else Ruff installed with `uv pip` or `pip` from the hashed `provision/ruff.txt` | else after an exit (`RET505` to `RET508`, the first in a chain at a time) | edit, turn, handoff |
| Rust, in a crate with a `Cargo.lock` | Clippy with `clippy/clippy.toml` merged over the repository's `clippy.toml` | `cargo clippy --locked` | else after an exit (`redundant_else`), function length (`too_many_lines`, counting code lines) | turn, handoff |

- A linter gets 2 seconds on an edit. PHPStan and Clippy, a pinned linter not yet measured, and one last measured over the budget wait for the end of the turn; the rules they cover wait with them. A pinned linter not yet installed waits for the handoff check, which installs it, and a turn notes it once. At a turn a linter gets 5 seconds: one that runs out, or was last measured over 5 seconds, waits for the handoff check with its rules, and you get one note. At a handoff a linter gets 400 seconds. A run that runs out of time counts as over the budget. The version probe and the file listing come out of the same budget, and each linter runs in its own process group, killed whole when its time runs out or when the hook or the style check is stopped with `SIGTERM`, `SIGINT` or `SIGHUP`
- At session start, a linter marked `warm = true` (PHPStan) runs once in the background on the branch's changed files, with the same layered configuration and cache as the turn, so the first turn does not pay for compiling its container. The hook returns at once; nothing is installed, and `AGENTS_LINTERS=off` skips it. One warm-up runs per repository at a time, held by a lock in `${XDG_STATE_HOME:-$HOME/.local/state}/agents/linters/`; another session's start skips it, and each linter it starts is killed with its process group after 400 seconds. `ai-context linters warm [DIRECTORY]` runs it by hand
- When a linter is missing, cannot be installed, fails, times out at a handoff, cannot parse a file or does not check it (a path the project excludes, a Rust file outside the crate), the regex rules run for that file instead, so coverage never drops. A linter that cannot be found or installed is noted once; a failed install is retried after an hour
- Vendored and generated files get no checks at all: files under a `vendor`, `node_modules`, `dist` or `build` folder of the repository, lockfiles, files with a generated marker such as `@generated` in their first lines, and files the repository marks `linguist-generated` or `linguist-vendored` in `.gitattributes`. The lists are data in `foreign.toml`
- Pinned installs (`tools/`, each built in a fresh folder and swapped in, so a bumped pin leaves nothing of the old one), the npm and uv caches, linter caches and measured timings all live in `${XDG_CACHE_HOME:-$HOME/.cache}/agents/linters/`. Set `AGENTS_LINTERS=off` to run only the regex rules
- Rules that stay regex: comments (linters cannot tell a new comment from an old one), line layout and chains, `forceFill`, `array_merge` into itself, the `??=` memo, `Throwable` parameters, Actions injected into an Action, `Log::` in `execute()`, the test-only PHP rules, generic and boolean names, new-file rules, SFC `<style>` blocks and block order, `SCREAMING_SNAKE_CASE`, more than one ternary on a line in scripts (ESLint only catches nesting), the folder rule, and every rule in Go, shell, Ruby and the other languages. Python keeps regex nesting, function length and literals: Ruff reports nesting at the outer block, counts statements rather than lines, and only flags literals in comparisons. Rust keeps regex nesting and literals: Clippy counts `impl` and `mod` blocks as nesting and has no literal lint

Languages are data. Each one is an entry in `registry/<language>.toml`, and an entry of the same name in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/linters/` replaces or adds one. An entry holds:

- `language`, `extensions`, `shebangs` and `excluded`: which files it covers
- `[linter]`:
  - `name`, `slow = true` to keep it off edits, and `warm = true` to run it in the background at session start
  - `span = "source"`: for a linter whose reported length counts only code lines (Clippy), the function's span runs from its header to its matching closing brace, or to the next line indented no deeper than the header, instead of the reported length. Braces in strings, char literals and line or block comments do not count, and only added code lines count as growth
  - `project`: paths of the project's own copy, searched upward from the file, with an optional `version = { file, minimum }` gate
  - `path`: the binary to look for on `PATH`
  - `root` and `requires`: marker files for the directory it runs in
  - `arguments`, with `{files}`, `{personal}` (this folder), `{cache}`, `{root}` and `{root_hash}`, plus `environment`
  - `format`: how its output is read. Generic: `sarif`, and `pattern`, a regular expression with `path`, `line`, `rule` and `message` groups. Specific: `eslint-json`, `ruff-json`, `phpstan-json`, `cargo-json`
  - `exit_codes`, and `passthrough`: rule prefixes reported in the linter's own words
  - `layer`: how the personal configuration is layered on the repository's, given to the arguments and environment as `{layer}`: `phpstan-neon`, `eslint-flat` or `clippy-toml`
  - `listing`: arguments that print the files the linter would check, for a linter that skips excluded files silently
- `[provision]`: the pinned copy installed when neither the project nor `PATH` has one: `installer`, the lockfiles it installs from as `files` (paths in this folder, copied into the install folder), the `executable` it leaves, an optional `runner` and the programs it `needs`. Every file installed is checked against a shipped hash: `npm` runs `npm ci --ignore-scripts` on `eslint/package-lock.json`, `pip` installs wheels only from a requirements file with a hash for each (`--require-hashes --only-binary :all:`, as `provision/ruff.txt`), and `download` fetches one file from an `https` `url` and keeps it only when it matches the entry's `sha256` (the PHPStan phar)
- `[rules]`: linter rule to rule name, with each rule's wording in `rules.toml`
- `[patterns]`: how to read values such as `{length}` out of the linter's message

Alongside the project's commit hooks:

- The check never asks a linter to fix files, so a hook's autofix cannot ping-pong with it
- A commit alone does not re-run the turn check: it runs when the content of the branch's changed files changes, so a hook that rewrites a file gets that file checked once more, and each finding is still reported once per line
- Every linter and hook the check starts carries `AGENTS_LINTERS_ACTIVE=1`; the hook does nothing when it sees it, so nothing started from the check can start the check again
- `ai-context linters hooks` lists the project's hook runners (`core.hooksPath`, `.git/hooks`, husky, lint-staged, simple-git-hooks, lefthook, pre-commit, captainhook, grumphp, overcommit, from `hooks.toml`) and the registered linters each one runs

Rules you keep out of this repository live in the same private directory, `${XDG_CONFIG_HOME:-$HOME/.config}/agents/linters/`, and load after the bundled ones:

- `phpstan/rules/*.php`: PHPStan rule classes, one per file named after the class, registered automatically, with helpers in `phpstan/support/*.php`
- `eslint/eslint.config.mjs`: flat config objects added after the personal rules, with their own plugins
- `<language>.toml`: registry entries, replacing a bundled entry of the same name

A private rule is reported in its own message when its identifier starts with `private.` (PHPStan) or `private/` (ESLint).

A changed file in a language with no entry gets the regex rules and one note to you per language per session, `No linter for <language>; regex rules only.` with the command to add one, shown beside the turn without blocking it. `languages.toml` lists the languages that are noted, so prose and data files are not.

To add a language the first time you use it, run `ai-context linters add <language> -- <linter> <arguments> [{files}]` in a project that has files in it. The command runs the linter on the project's files (or the `--sample` files you name) and writes `${XDG_CONFIG_HOME:-$HOME/.config}/agents/linters/<language>.toml` only when one of the formats in `formats.toml` (SARIF, or `path:line: message` lines ending in a bracketed or parenthesised rule id) reads a finding on those files from that output. Otherwise it writes nothing and exits 1, so pick a sample the linter reports on, or arguments that print one of those formats. The entry is used from the next run; map its rule ids under `[rules]` to report them in the style check's wording. Shell (`.sh`, `.bash`, not zsh) has a standard ShellCheck entry: `ai-context linters add shell` alone runs it the same way and writes it only when its output reads. A language that already has an entry, bundled or private, is refused. The hook never picks or installs a linter on its own beyond the registry.

To add a rule:

1. Write it for the linter: a PHPStan rule class in `phpstan/rules/` (namespace `PersonalPHPStan\Rules`, identifier `personal.<name>`, registered automatically), an ESLint rule in `eslint/` registered under the `personal` plugin in `eslint.config.mjs`, or a code the linter's arguments select
2. Map the linter's rule id to a rule name under `[rules]` in its registry entry. A new rule name needs its wording in `rules.toml`; its `regex` prefixes make the matching regex finding give way when the linter checked the file
3. Add a failing and a clean fixture to `tests/linters.sh`

### Weakened verification

The same hook flags changes that make work easier to pass rather than more correct. It reads `${XDG_CONFIG_HOME:-$HOME/.config}/agents/weakening`:

```text
added my-app *.ts @ts-(ignore|expect-error)
added my-app tests/*.ts \b(it|describe)\.skip\(
removed my-app tests/*.ts \bexpect\(
changed my-app tsconfig.json
changed * *AGENTS.md agent instructions change outside the task
```

- `added <repository> <path glob> <pattern>` matches lines the edit adds
- `removed <repository> <path glob> <pattern>` matches lines the edit deletes without adding as many matching lines back, so a deleted assertion is flagged and a reworded one is not
- `changed <repository> <path glob> [<reason>]` matches files the edit writes, and shows the reason when there is one

Each finding is reported once per session. The agent undoes it or says why it is needed. Nothing is refused.

### Finished-work claims

When a turn ends on a claim that the work is finished ("Done.") and the handoff checks you configured have not passed since the last edit, the agent is told once to run them, by the hook's full path, or say what is unverified. "Ready" on its own describes a state ("the worktree is ready"), so it counts only as "ready for review", "ready for your review", "ready to merge" and the like. A phrase inside a condition ("until the data is fixed", "once the build is done") is not a claim, and neither is a named state ("the ticket is now Done"), or a pull request's or review thread's state ("PR #12 is Ready", "the threads on #12 are resolved").

The same claim also needs evidence from the session's tool calls, its subagents' included, made after the last edit in each repository:

- A change to a UI file (templates, components, views, styles) needs a visual check after its last edit: a screenshot or page-capture tool, a `screenshot` action, or an image a command wrote that the agent then read
- A change to any other file that is not docs, tests or config needs a run on real input after its last edit: an HTTP or database client (`curl`, `psql`, ...), a framework command (`artisan`, `manage.py`, ...), a package script run on an input that is not a test, lint, build or server, the changed script itself (not an in-place rewrite or a syntax check of it), or a database, HTTP or browser-navigation tool from an MCP server. Tests, linters and text tools (`grep`, `git`, ...) alone do not count
- The reply has to cite it: the image's name, a token of the command in a code span, a path or URL it used, or the word "screenshot" for a tool capture

Each gap blocks once per file edit, naming the files. A claim in reply to a question that changed nothing, and a subagent's report to its parent, need no evidence, though the handoff reminder still applies. Add patterns in the same `verify-changes` file:

```text
evidence ui *.screen
evidence visual \bsnap_page\b
evidence data-tool ^mcp__warehouse__
evidence data-command \bshopctl\b
```

`ui` takes a path glob; `visual` and `data-tool` match tool names, `data-command` a shell command. Each adds to the defaults.

Claims are found by the detector from [Andon](https://github.com/PrimeFoldTools/Andon), copied unchanged under its MIT license into `.agents/hooks/agent_hooks/third_party/andon/`, with its corpus in `tests/third_party/andon/`.

### Background commands

When a turn ends while a background command Claude started, or one of its subagents started, is still running, Claude is told once per command to stop it or say why it keeps running. Commands come from the session transcript: a background Bash call that has no completion notice and was not stopped. Each one counts only while a process still holds its output file, and the report lists those processes and any ports they listen on. A command Claude is still waiting on counts too, so it is reported once, unless one sentence of the reply names it (by task id, description or program) and says it keeps running in the background or that the reply waits on it (waiting on the user does not count). A program name counts only when no other running command uses it. The `watch-pr` watcher and Plannotator review servers are meant to keep running and are never reported. A subagent whose background commands still have a live process is treated as paused, since it resumes when they finish: its commands, and the repositories it edited, are left to it, whatever its transcript says. Once it is stopped, killed or fails, its live commands count for the parent, until a message resumes it. Processes detached from the command's output (`nohup ... &`, terminal panes) are not tracked.

### Response rules

`${XDG_CONFIG_HOME:-$HOME/.config}/agents/response-rules` lists patterns a reply must not contain, one `<name> <pattern>` per line. A reply that breaks one is sent back once, naming each rule with the text that broke it, and Claude sends only the sentences that fix it rather than the whole reply again. A line starting with `after-edits` applies only to a reply ending a turn that edited files. Patterns are Python regular expressions searched in the reply's prose, outside code and quotes.

```text
em-dash —
after-edits permission-question (?i)\bwant me to\b[^?\n]*\?\W*\Z
```

## Check and restore

```bash
ai-context doctor [--global]               # check an installation
ai-context history [--global]              # list saved versions
ai-context rollback [SNAPSHOT_ID] [--global]  # restore a version
ai-context linters add LANGUAGE -- LINTER  # add a language once its linter's output reads
ai-context linters hooks [DIRECTORY]       # list commit hook runners and their linters
ai-context linters warm [DIRECTORY]        # fill the slow linters' caches
ai-context hooks status                    # summarise hook runs
```

## Update

```bash
git -C "$HOME/.local/share/ai-context" pull --ff-only
ai-context install --global
```

Run a project install separately for projects that use local context.

## Development

Canonical skills live in `resources/payload/.agents/skills/`. The installer also copies each into `.claude/skills/`.

Keep skills generic across platforms and shells. A per-user skill setting goes in `${XDG_CONFIG_HOME:-$HOME/.config}/agents/{skill}`, one file per skill.

Evals live in `evals/`; see [evals/README.md](evals/README.md). After changes, run the regression suite (requires [ShellCheck](https://www.shellcheck.net/)):

```bash
task test
```

## License

MIT. See [LICENSE.md](LICENSE.md).
