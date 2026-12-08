from __future__ import annotations

import functools
import os
import subprocess

KNOWN_NAMES: dict[str, str] = {}


def git_output(directory: str, *arguments: str) -> str:
    try:
        return subprocess.run(["git", "-C", directory, *arguments], capture_output=True, text=True, errors="replace", check=False).stdout
    except OSError:
        return ""


def git(directory: str, *arguments: str) -> str:
    return git_output(directory, *arguments).strip()


def git_fields(directory: str, *arguments: str) -> list[str]:
    return [field for field in git_output(directory, *arguments).split("\0") if field]


@functools.cache
def toplevel(directory: str) -> str:
    return git(directory, "rev-parse", "--show-toplevel")


def repository_name(root: str) -> str:
    if root not in KNOWN_NAMES:
        KNOWN_NAMES[root] = name_from_remote(root)

    return KNOWN_NAMES[root]


def remember(root: str, name: str) -> None:
    KNOWN_NAMES[root] = name


def name_from_remote(root: str) -> str:
    remote = git(root, "remote", "get-url", "origin")

    if not remote:
        return os.path.basename(root)

    repository_path = remote.rstrip("/")
    last_segment = repository_path.rsplit("/", 1)[-1]

    return last_segment.removesuffix(".git")
