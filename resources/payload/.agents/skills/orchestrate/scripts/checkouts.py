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


def head(path: str) -> str:
    return run_git(path, "rev-parse", "HEAD").stdout.strip()


def worktrees(path: str) -> list[dict[str, str]]:
    listed = run_git(path, "worktree", "list", "--porcelain").stdout
    entries = [dict(line.partition(" ")[::2] for line in block.splitlines()) for block in listed.split("\n\n") if block.strip()]

    return [{**entry, "worktree": os.path.realpath(entry["worktree"])} for entry in entries if "worktree" in entry]


def worktree_entry(path: str) -> dict[str, str]:
    real_path = os.path.realpath(path)

    return next((entry for entry in worktrees(path) if entry["worktree"] == real_path), {})


def local_only_work(path: str, pushed_heads: frozenset[str] = frozenset()) -> list[str]:
    if not os.path.isdir(path):
        return []

    status = run_git(path, "status", "--porcelain", "--untracked-files=all")

    if status.returncode != 0:
        return [path + ": git status failed"]

    uncommitted = len(status.stdout.splitlines())
    noun = "file" if uncommitted == 1 else "files"
    problems = [path + ": " + str(uncommitted) + " uncommitted " + noun] if uncommitted else []

    return problems if head(path) in pushed_heads or is_on_a_remote(path) else [*problems, path + ": commits on no remote"]
