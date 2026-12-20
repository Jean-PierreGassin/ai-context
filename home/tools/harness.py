import json
import pathlib
import re
import sys
import time

import checks
import commit
from changes import last_commit, root_of, try_git


def edited_paths(event: dict) -> list[str]:
    given = event.get("tool_input") or event.get("toolCall", {}).get("args") or {}
    named = [given.get(key) for key in ("file_path", "path", "TargetFile", "AbsolutePath") if given.get(key)]
    patch = str(given.get("command") or given.get("input") or given.get("patch") or "")
    named += re.findall(r"^\*\*\* (?:Add|Update) File: (.+)$", patch, re.MULTILINE)
    folder = pathlib.Path(event.get("cwd") or pathlib.Path.cwd())

    return [str(folder / pathlib.Path(path).expanduser()) for path in named]


def after_edit(event: dict) -> str:
    return "\n".join(
        filter(None, (commit.edited(path) for path in edited_paths(event) if pathlib.Path(path).is_file()))
    )


def roots(folder: str) -> list[str]:
    workspace = pathlib.Path.home() / "workspace"
    found = [root_of(folder)]
    found += [str(path.parent) for glob in (".git", "*/.git", "repos/*/.git") for path in workspace.glob(glob)]

    return [root for root in dict.fromkeys(found) if root]


def end_of_turn(folder: str) -> str:
    turn_seconds = 50
    deadline, found = time.monotonic() + turn_seconds, []

    for root in roots(folder):
        names = try_git(root, "diff", "--name-only", "--diff-filter=d", "HEAD").splitlines()
        names += try_git(root, "ls-files", "--others", "--exclude-standard").splitlines()
        files = sorted({name for name in names if name})
        found += checks.blocking(root, checks.findings(root, files, last_commit(root), deadline)) if files else []

    return "\n".join(["Before you finish, fix what your changes caused:", *found]) if found else ""


def edit_answer(harness: str, event: dict) -> dict | None:
    context = {"additionalContext": text} if (text := after_edit(event)) else None

    if harness == "antigravity" or not context:
        return context

    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", **context}}


def turn_answer(event: dict) -> dict | None:
    text = "" if event.get("stop_hook_active") else end_of_turn(event.get("cwd") or str(pathlib.Path.cwd()))

    return {"decision": "block", "reason": text} if text else None


def main(arguments: list[str]) -> int:
    harness, event_name = [*arguments, "", ""][:2]

    if event_name not in ("edit", "turn"):
        raise SystemExit("usage: harness.py claude|codex|antigravity|amp edit|turn < event.json")

    text = sys.stdin.read() if not sys.stdin.isatty() else ""
    event = json.loads(text) if text.strip() else {}

    if harness == "amp":
        found = end_of_turn(str(pathlib.Path.cwd())) if event_name == "turn" else after_edit(event)
        print(found) if found else None
        return 0

    if found := edit_answer(harness, event) if event_name == "edit" else turn_answer(event):
        print(json.dumps(found))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
