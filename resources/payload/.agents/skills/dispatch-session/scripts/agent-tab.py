#!/usr/bin/env python3
from __future__ import annotations

import fcntl
import importlib
import json
import os
import pathlib
import subprocess
import sys
from typing import Any

INSTALL_ROOT_DEPTH = 4
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))

locations = importlib.import_module("agent_hooks.locations")
session_name = importlib.import_module("agent_hooks.session_name")

USAGE = "usage: agent-tab.py <folder> <label> -- <command> [<argument>...]"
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


def area_session(area: str) -> str:
    sessions = rex("session", "list", "--json").get("sessions") or []
    matching = [str(session.get("session_id")) for session in sessions if isinstance(session, dict) and session.get("label") == area]

    return max(matching, default="")


def open_tab(folder: str, label: str, command: list[str]) -> tuple[str, str]:
    area = session_name.area_for(folder)
    session = area_session(area) if area else ""

    if session:
        window = rex("window", "new", "-s", session, "--focus=false", "--cwd", folder, "--json", label, "--", *command)
        return session, str(window.get("window_id") or "")

    created = rex("new", area or label, "--window", label, "--cwd", folder, "--json", "--", *command)
    windows = created.get("initial_windows") or [{}]

    return str(created.get("session_id") or ""), str(windows[0].get("window_id") or "")


def parse(arguments: list[str]) -> tuple[str, str, list[str]]:
    if "--" not in arguments:
        return "", "", []

    separator = arguments.index("--")
    fixed, command = arguments[:separator], arguments[separator + 1 :]

    return (fixed[0], fixed[1], command) if len(fixed) == FIXED_ARGUMENT_COUNT else ("", "", [])


def main(arguments: list[str]) -> int:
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
            session, window = open_tab(os.path.realpath(folder), label, command)
    except RexError as error:
        print(error, file=sys.stderr)
        return 1

    print(session + " " + window)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
