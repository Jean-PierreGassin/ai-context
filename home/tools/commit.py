from __future__ import annotations

import fnmatch
import pathlib
import shlex
import subprocess
import sys

import style
from changes import added_lines, git, repository, root_of, setting, try_git, untracked_lines


def waiting_lines(repo: str, includes_unstaged: bool) -> dict[str, dict[int, str]]:
    if includes_unstaged:
        return {**added_lines(repo, "HEAD"), **untracked_lines(repo)}

    return added_lines(repo, "HEAD", "--cached")


def configured(phase: str, repo: str, files: list[str]) -> list[tuple[str, list[str]]]:
    name = repository(repo)
    matches = []

    for line in setting("commit"):
        line_phase, repository_glob, path_glob, command = line.split(maxsplit=3)
        paths = [path for path in files if fnmatch.fnmatch(path, path_glob)]

        if line_phase == phase and paths and fnmatch.fnmatch(name, repository_glob):
            matches.append((command, paths))

    return matches


def run(command: str, root: str, files: list[str]) -> str:
    filled = command.replace("$FILES", shlex.join(files))
    result = subprocess.run(filled, shell=True, cwd=root, capture_output=True, text=True, check=False)

    return "" if result.returncode == 0 else f"{command}\n{(result.stdout + result.stderr).strip()}"


def format_files(root: str, files: list[str], includes_unstaged: bool) -> None:
    partly_staged = set() if includes_unstaged else set(git(root, "diff", "--name-only").splitlines())
    whole_files = [file for file in files if file not in partly_staged]

    for command, paths in configured("format", root, whole_files):
        run(command, root, paths)

        if not includes_unstaged:
            git(root, "add", "--", *paths)


def problems(repo: str, includes_unstaged: bool = True) -> list[str]:
    root = root_of(repo)

    if not root or not try_git(root, "rev-parse", "HEAD") or try_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        return []

    files = [path for path in waiting_lines(root, includes_unstaged) if (pathlib.Path(root) / path).is_file()]
    format_files(root, files, includes_unstaged)
    found = [run(command, root, paths) for command, paths in configured("lint", root, files)]
    kept = style.kept(root)
    findings = [
        finding for finding in style.findings(root, waiting_lines(root, includes_unstaged)) if not kept.get(finding.id)
    ]

    return [problem for problem in found if problem] + [str(finding) for finding in findings]


if __name__ == "__main__":
    found = problems(sys.argv[1] if len(sys.argv) > 1 else ".")
    print("\n".join(found))
    sys.exit(1 if found else 0)
