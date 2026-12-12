import fnmatch
import pathlib
import re
import shlex
import subprocess

import style
from changes import added_lines, git, repository, root_of, setting, try_git, untracked_lines

Added = tuple[str, list[str]]


def files_in(root: str, added: list[Added], stages_all: bool) -> list[str]:
    listed = git(root, "diff", "--name-only", "--cached", "HEAD").splitlines()
    listed += git(root, "diff", "--name-only", "HEAD").splitlines() if stages_all else []
    dry_runs = [try_git(directory, "add", "--dry-run", *arguments) for directory, arguments in added if arguments]
    listed += [name for dry_run in dry_runs for name in re.findall(r"^add '(.+)'$", dry_run, re.MULTILINE)]

    return [path for path in dict.fromkeys(listed) if (pathlib.Path(root) / path).is_file()]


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


def problems(repo: str, added: list[Added], stages_all: bool) -> list[str]:
    root = root_of(repo)

    if not root or not try_git(root, "rev-parse", "HEAD") or try_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        return []

    files = files_in(root, added, stages_all)
    found = format_files(root, files)
    found += [run(command, root, paths) for command, paths in configured("lint", root, files)]
    lines = added_lines(root, "HEAD") | untracked_lines(root)
    findings = style.open_findings(root, {path: lines[path] for path in files if path in lines})

    return [problem for problem in found if problem] + findings
