from __future__ import annotations

import os
import re
from collections.abc import Iterator

from agent_hooks import event

ABSOLUTE_PATH = re.compile(r"(?<![\w/~.-])(~?/[\w.@%+=:,/-]+)")
TRAILING_PUNCTUATION = ".,:;"


def checkout_root(path: str) -> str:
    current = path

    while not os.path.exists(os.path.join(current, ".git")):
        parent = os.path.dirname(current)

        if parent == current:
            return ""

        current = parent

    return current


def named_paths(prompt: str) -> Iterator[str]:
    for match in ABSOLUTE_PATH.finditer(prompt):
        path = os.path.realpath(os.path.expanduser(match.group(1).rstrip(TRAILING_PUNCTUATION)))

        while not os.path.exists(path):
            path = os.path.dirname(path)

        yield path


def other_working_folder(prompt: str, working_directory: str) -> str:
    own_root = checkout_root(os.path.realpath(working_directory))

    for path in named_paths(prompt):
        root = checkout_root(path)
        is_linked_worktree = bool(root) and os.path.isfile(os.path.join(root, ".git"))

        if root and root != own_root and (path == root or is_linked_worktree):
            return root

    return ""


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    tool_input = hook_event.get("tool_input", {})

    if tool_input.get("isolation") != "worktree":
        return 0

    folder = other_working_folder(str(tool_input.get("prompt", "")), str(hook_event.get("cwd") or os.getcwd()))

    if folder:
        event.deny(
            "isolation: worktree confines the agent to a new worktree of this repository, so it cannot work in " + folder + ". "
            "Start it without isolation and brief it to work only in " + folder + "."
        )

    return 0
