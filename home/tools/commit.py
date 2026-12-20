import fnmatch
import os
import pathlib
import re
import shlex
import subprocess
import sys

import style
from approvals import git_parts
from changes import added_lines, git, last_commit, repository, root_of, setting, try_git, untracked_lines
from quoting import hide_literals
from shell import Command

Added = tuple[str, list[str]]


def files_taken(repo: str, arguments: list[str], added: list[Added]) -> list[str]:
    root = root_of(repo)

    if not root:
        return []

    stages_all = any(re.fullmatch(r"-[a-zA-Z]*a[a-zA-Z]*|--all", word) for word in arguments)
    named = [word for word in arguments if not word.startswith("-") and os.path.exists(os.path.join(repo, word))]
    listed = git(root, "diff", "--name-only", "--cached", last_commit(root)).splitlines()
    listed += git(root, "diff", "--name-only", last_commit(root)).splitlines() if stages_all else []
    dry_runs = [try_git(folder, "add", "--dry-run", *paths) for folder, paths in [*added, (repo, named)] if paths]
    listed += [name for dry_run in dry_runs for name in re.findall(r"^add '(.+)'$", dry_run, re.MULTILINE)]

    return [path for path in dict.fromkeys(listed) if pathlib.Path(root, path).is_file()]


def writes_file(command_line: str) -> bool:
    return bool(re.search(r">(?!\s*/dev/null|&)", hide_literals(command_line)))


def changes_files(command: Command, writes: bool) -> bool:
    if command.name != "git":
        reads = command.name in (
            *("cd", "cat", "echo", "printf", "pwd", "ls", "head", "tail", "grep", "rg"),
            *("wc", "cut", "sort", "uniq", "jq", "which", "test", "true", "date"),
        )
        return not (command.hands_over or reads and not writes)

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

    return writes or not (leaves_files or creates_branch or lists_stash)


def configured(phase: str, repo: str, files: list[str]) -> list[tuple[str, list[str]]]:
    name = repository(repo)
    matches = []

    for line in setting("commit"):
        line_phase, repository_glob, path_glob, command = line.split(maxsplit=3)
        paths = [path for path in files if fnmatch.fnmatch(path, path_glob)]

        if line_phase == phase and paths and fnmatch.fnmatch(name, repository_glob.lower()):
            matches.append((command, paths))

    return matches


def run(command: str, root: str, files: list[str]) -> str:
    filled = command.replace("$FILES", shlex.join(files))
    result = subprocess.run(filled, shell=True, cwd=root, capture_output=True, text=True, check=False)

    return "" if result.returncode == 0 else f"{command}\n{(result.stdout + result.stderr).strip()}"


def format_files(root: str, files: list[str]) -> list[str]:
    unstaged, staged = (set(git(root, "diff", "--name-only", *how).splitlines()) for how in ([], ["--cached"]))

    failures = []

    for command, paths in configured("format", root, [file for file in files if not {file} & unstaged & staged]):
        failures.append(run(command, root, paths))
        ready = [path for path in paths if path in staged]
        git(root, "add", "--", *ready) if ready else None

    return failures


def edited(path: str) -> str:
    root = root_of(str(pathlib.Path(path).parent))
    file = os.path.relpath(path, root) if root else ""

    if not file or file.startswith("..") or try_git(root, "check-ignore", file):
        return ""

    half_staged = all(try_git(root, "diff", "--name-only", *how, "--", file) for how in ([], ["--cached"]))
    formatting = [] if half_staged else [file]
    before = pathlib.Path(path).read_bytes()
    found = [run(command, root, paths) for command, paths in configured("format", root, formatting)]

    if pathlib.Path(path).read_bytes() != before:
        found.append(f"{file} was formatted, so read it again before the next edit")

    if try_git(root, "ls-files", "--", file):
        lines = added_lines(root, last_commit(root)).get(file, {})
    else:
        lines = dict(enumerate(pathlib.Path(path).read_text(errors="replace").splitlines(), 1))

    found += style.open_findings(root, {file: lines})

    return "\n".join(filter(None, found))


def refusal(repo: str, files: list[str]) -> str:
    root = root_of(repo)

    if not files or try_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        return ""

    found = format_files(root, files)
    found += [run(command, root, paths) for command, paths in configured("lint", root, files)]
    lines = added_lines(root, last_commit(root)) | untracked_lines(root)
    found += style.open_findings(root, {path: lines[path] for path in files if path in lines})
    return (
        "\n".join(
            [
                "Fix each that this commit caused, and leave findings that were already there. A rule that is wrong is the user's to change in ai-context.",
                *filter(None, found),
            ]
        )
        if any(found)
        else ""
    )


if __name__ == "__main__":
    print(edited(os.path.abspath(sys.argv[1])))
