import os
import pathlib
import re
import sys
import time

import checks
import policy
import style
from approvals import git_parts
from changes import git, last_commit, root_of, try_git
from checks import planned
from commit_line import run
from formatters import project_formatter
from quoting import hide_literals
from report import changed
from shell import Command

Added = tuple[str, list[str]]


def files_taken(repo: str, arguments: list[str], added: list[Added]) -> list[str]:
    root = root_of(repo)

    if not root:
        return []

    stages_all = any(re.fullmatch(r"-[a-zA-Z]*a[a-zA-Z]*|--all", word) for word in arguments)
    named = [
        word
        for word in arguments
        if not word.startswith("-") and os.path.exists(pathlib.Path(repo, word))  # noqa: PTH110, RUF100
    ]
    listed = git(root, "diff", "--name-only", "--cached", last_commit(root)).splitlines()
    listed += git(root, "diff", "--name-only", last_commit(root)).splitlines() if stages_all else []
    dry_runs = [try_git(folder, "add", "--dry-run", *paths) for folder, paths in [*added, (repo, named)] if paths]
    listed += [name for dry_run in dry_runs for name in re.findall(r"^add '(.+)'$", dry_run, re.MULTILINE)]

    return [path for path in dict.fromkeys(listed) if pathlib.Path(root, path).is_file()]


def writes_file(command_line: str) -> bool:
    return bool(re.search(r">(?!\s*/dev/null|&)", hide_literals(command_line)))


def changes_files(command: Command, *, is_writing: bool) -> bool:
    if command.name != "git":
        reads = command.name in (
            *("cd", "cat", "echo", "printf", "pwd", "ls", "head", "tail", "grep", "rg"),
            *("wc", "cut", "sort", "uniq", "jq", "which", "test", "true", "date"),
        )
        return not (command.hands_over or (reads and not is_writing))

    _, subcommand, arguments = git_parts(command)
    names = [word for word in arguments if not word.startswith("-")]
    creates_branch = (
        subcommand in ("switch", "checkout") and {"-c", "-b", "--create"} & set(arguments) and len(names) == 1
    )
    lists_stash = subcommand == "stash" and names[:1] in (["list"], ["show"])
    leaves_files = subcommand in (
        *("add", "commit", "status", "diff", "log", "show", "rev-parse", "branch", "tag", "fetch", "remote"),
        *("ls-files", "ls-tree", "ls-remote", "config", "describe", "blame", "reflog", "merge-base", "rev-list"),
        *("shortlog", "grep", "cat-file", "show-ref", "for-each-ref"),
    )

    return is_writing or not (leaves_files or creates_branch or lists_stash)


def edited(path: str) -> str:
    root = root_of(str(pathlib.Path(path).parent))
    file = os.path.relpath(path, root) if root else ""

    if not file or file.startswith("..") or try_git(root, "check-ignore", file):
        return ""

    edit_seconds = 20
    half_staged = all(try_git(root, "diff", "--name-only", *how, "--", file) for how in ([], ["--cached"]))
    is_owned = policy.project_formats(root, file)
    formatting = [] if half_staged or is_owned else [file]
    owner = project_formatter(root, file) if is_owned and not half_staged else ""
    before = pathlib.Path(path).read_bytes()
    found = [run(command, root, paths) for command, paths in planned("format", root, formatting)]
    fixes_while_linting = "eslint" in owner
    found += [run(owner, root, [file])] if owner and not fixes_while_linting else []
    fixing = {"AI_CONTEXT_ESLINT_FIX": "1"} if fixes_while_linting else {}
    linted = checks.run_lint(root, [file], time.monotonic() + edit_seconds, fixing, "fast")

    if pathlib.Path(path).read_bytes() != before:
        found.append(f"{file} was formatted, so read it again before the next edit")

    found += [text for name, text in linted if name != "skipped"]
    found += style.open_findings(root, {file: changed(root).get(file, {})})

    return "\n".join(filter(None, found))


def refusal(repo: str, files: list[str], started: float) -> str:
    root = root_of(repo)
    is_merging = try_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD")

    if not files or is_merging or policy.of(root)["mode"] != "enforce" or checks.hook_is_on(root):
        return ""

    lint_seconds = 45
    found = checks.blocking(root, checks.findings(root, files, last_commit(root), started + lint_seconds, "fast"))

    return "\n".join([checks.INTRO, *found]) if found else ""


if __name__ == "__main__":
    print(edited(os.path.normpath(pathlib.Path(sys.argv[1]).absolute())))
