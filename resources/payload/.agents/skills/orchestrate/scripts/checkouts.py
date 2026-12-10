from __future__ import annotations

import os
import subprocess


def run_git(path: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", path, *arguments], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, check=False)


def is_linked_worktree(path: str) -> bool:
    if not os.path.isdir(path):
        return False

    directories = run_git(path, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir").stdout.split()

    return len(set(directories)) > 1


def is_on_a_remote(path: str) -> bool:
    return bool(run_git(path, "for-each-ref", "--count=1", "--contains", "HEAD", "refs/remotes").stdout.strip())


def local_only_work(path: str) -> list[str]:
    if not os.path.isdir(path):
        return []

    status = run_git(path, "status", "--porcelain", "--untracked-files=all")

    if status.returncode != 0:
        return [path + ": git status failed"]

    uncommitted = len(status.stdout.splitlines())
    noun = "file" if uncommitted == 1 else "files"
    problems = [path + ": " + str(uncommitted) + " uncommitted " + noun] if uncommitted else []

    return problems if is_on_a_remote(path) else [*problems, path + ": commits on no remote"]
