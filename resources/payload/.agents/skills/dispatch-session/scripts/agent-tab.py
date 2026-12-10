#!/usr/bin/env python3
from __future__ import annotations

import fcntl
import glob
import importlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
from typing import Any

INSTALL_ROOT_DEPTH = 4
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))

locations = importlib.import_module("agent_hooks.locations")
session_name = importlib.import_module("agent_hooks.session_name")

USAGE = "usage: agent-tab.py [--task <task>] <folder> <label> -- <command> [<argument>...]"
PICK_MODEL = "haiku"
PICK_TIMEOUT_SECONDS = 20
SUMMARY_LENGTH = 300
README_DECORATION = ("#", "<", "!", "[!", "```", "---")
PICK_INSTRUCTIONS = (
    "Pick the folder whose code the task is about: the app, site or tool it names or describes. "
    "A folder holding other listed folders is only for work on that folder itself. "
    "Use the folder it was started in only when the task gives no clue. "
    "Reply with only that folder's path, exactly as listed."
)
USAGE_STATUS = 2
FIXED_ARGUMENT_COUNT = 2
STATE_NAME = "agent-tab"


class RexError(Exception):
    pass


def rex(*arguments: str) -> dict[str, Any]:
    try:
        completed = subprocess.run(["rex", *arguments], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
    except OSError as error:
        raise RexError("rex could not run: " + str(error)) from error

    if completed.returncode != 0:
        raise RexError(completed.stderr.strip() or "rex " + arguments[0] + " failed")

    try:
        result = json.loads(completed.stdout)
    except ValueError as error:
        raise RexError("rex " + arguments[0] + " printed no JSON") from error

    return result if isinstance(result, dict) else {}


def open_tab(folder: str, label: str, command: list[str]) -> tuple[str, str]:
    area = session_name.area_for(folder)
    session = session_name.area_session(area) if area else ""

    if session:
        window = rex("window", "new", "-s", session, "--focus=false", "--cwd", folder, "--json", label, "--", *command)
        return session, str(window.get("window_id") or "")

    created = rex("new", area or label, "--window", label, "--cwd", folder, "--json", "--", *command)
    windows = created.get("initial_windows") or [{}]

    return str(created.get("session_id") or ""), str(windows[0].get("window_id") or "")


def area_folders() -> list[tuple[str, str]]:
    folders = []

    for area, patterns in session_name.listed_areas():
        for pattern in patterns:
            folders += [(area, os.path.realpath(path)) for path in sorted(glob.glob(pattern)) if os.path.isdir(path)]

    return folders


def folder_summary(folder: str) -> str:
    try:
        readme = pathlib.Path(folder, "README.md").read_text(errors="replace")
    except OSError:
        return ""

    paragraph = []

    for line in (line.strip() for line in readme.splitlines()):
        if paragraph and not line:
            break

        if line and not line.startswith(README_DECORATION):
            paragraph.append(line)

    summary = " ".join(paragraph)[:SUMMARY_LENGTH]

    return "\n  About: " + summary if summary else ""


def picked_folder(task: str, fallback: str) -> str:
    folders = area_folders()

    if not task.strip() or not folders:
        return fallback

    listing = "\n".join(area + ": " + folder + folder_summary(folder) for area, folder in folders)
    command = ["claude", "-p", "--model", PICK_MODEL, "--tools", "", "--no-session-persistence", "--setting-sources", "", "--strict-mcp-config"]

    try:
        completed = subprocess.run(
            [*command, "--system-prompt", PICK_INSTRUCTIONS, "Folders:\n" + listing + "\n\nStarted in: " + fallback + "\nTask: " + task],
            cwd=tempfile.gettempdir(),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=PICK_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return fallback

    answer = completed.stdout.strip()

    return answer if completed.returncode == 0 and answer in {folder for _area, folder in folders} else fallback


def parse(arguments: list[str]) -> tuple[str, str, list[str]]:
    if "--" not in arguments:
        return "", "", []

    separator = arguments.index("--")
    fixed, command = arguments[:separator], arguments[separator + 1 :]

    return (fixed[0], fixed[1], command) if len(fixed) == FIXED_ARGUMENT_COUNT else ("", "", [])


def main(arguments: list[str]) -> int:
    task, arguments = (arguments[1], arguments[2:]) if arguments[:1] == ["--task"] and len(arguments) > 1 else ("", arguments)
    folder, label, command = parse(arguments)

    if not folder or not label.strip() or not command:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    if not os.path.isdir(folder):
        print("not a folder: " + folder, file=sys.stderr)
        return USAGE_STATUS

    lock_path = locations.state_directory(STATE_NAME) / "lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        with open(lock_path, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            session, window = open_tab(picked_folder(task, os.path.realpath(folder)), label, command)
    except RexError as error:
        print(error, file=sys.stderr)
        return 1

    print(session + " " + window)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
