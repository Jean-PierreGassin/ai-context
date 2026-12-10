#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import os
import pathlib
import subprocess
import sys
from typing import Any

INSTALL_ROOT_DEPTH = 4
SKILLS_DEPTH = 2
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
session_name = importlib.import_module("agent_hooks.session_name")

AGENT_TAB = SCRIPT_PATH.parents[SKILLS_DEPTH] / "dispatch-session" / "scripts" / "agent-tab.py"
USAGE = "usage: sessions.py open <folder> <label> [--track <id>] -- <command> [<argument>...]\n       sessions.py status [<area>]"
USAGE_STATUS = 2
REPORTED_STATES = ("blocked", "error", "working", "idle", "done")
UNLISTED_STATE = "idle"
NO_AGENT = "no agent"
RUNNING = "running"
CLOSED = "closed"
UNKNOWN = "unknown"
STATES_BY_URGENCY = ("blocked", "error", UNKNOWN, "working", RUNNING, "idle", "done", NO_AGENT, CLOSED)
SHELLS = frozenset({"bash", "dash", "fish", "ksh", "sh", "tcsh", "zsh"})


def window_blocks(window: dict[str, Any]) -> list[str]:
    return [str(block.get("block_id")) for layer in window.get("layers") or [] for block in layer.get("blocks") or []]


def open_windows(session: str) -> dict[str, list[str]] | None:
    listing = session_name.rex_json("window", "ls", "-s", session, "--json")

    if "windows" in listing:
        return {str(window.get("window_id")): window_blocks(window) for window in listing["windows"] or [] if isinstance(window, dict)}

    sessions = session_name.rex_json("session", "list", "--json").get("sessions")
    live_sessions = {str(listed.get("session_id")) for listed in sessions or [] if isinstance(listed, dict)}

    return {} if sessions is not None and session not in live_sessions else None


def unreported_state(session: str, block: str) -> str:
    answer = session_name.rex_json("block", "call", "-s", session, "-b", block, "process")

    if not answer:
        return UNKNOWN

    foreground = answer.get("foreground") or {}

    if not foreground:
        return NO_AGENT if answer.get("last_exit") is not None else UNKNOWN

    return NO_AGENT if foreground.get("name") in SHELLS else RUNNING


def block_state(session: str, block: str) -> str:
    answer = session_name.rex_json("block", "call", "-s", session, "-b", block, "program_status")

    if "records" not in answer:
        return UNKNOWN

    reported = {record.get("state") for record in answer["records"] or [] if isinstance(record, dict)}

    if not reported:
        return unreported_state(session, block)

    known = {state if state in REPORTED_STATES else UNLISTED_STATE for state in reported}

    return next(state for state in STATES_BY_URGENCY if state in known)


def pane_states(window: dict[str, Any], open_blocks: dict[str, list[str]] | None) -> list[str]:
    if open_blocks is None:
        return [UNKNOWN]

    if window["window_id"] not in open_blocks:
        return [CLOSED]

    return [block_state(window["session_id"], block) for block in open_blocks[window["window_id"]]]


def most_urgent(states: list[str]) -> str:
    return next((state for state in STATES_BY_URGENCY if state in states), NO_AGENT)


def tab_state(states: list[str]) -> str:
    reported = [state for state in states if state in REPORTED_STATES]

    return most_urgent(reported or states)


def record_window(stored: dict[str, Any], area: str, window: dict[str, Any]) -> None:
    stored.setdefault("area", area)
    stored.setdefault("windows", []).append(window)


def open_window(folder: str, label: str, track: str, command: list[str]) -> int:
    opened = subprocess.run(
        [sys.executable, str(AGENT_TAB), folder, label, "--", *command],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )

    if opened.returncode != 0:
        sys.stderr.write(opened.stderr)
        return opened.returncode

    session, window_id = opened.stdout.split()
    area = session_name.area_for(folder) or label
    window = {"session_id": session, "window_id": window_id, "label": label, "folder": folder, "track": track}
    board.store(area).update(lambda stored: record_window(stored, area, window))
    print(area, session, window_id)

    return 0


def window_line(area: str, window: dict[str, Any], state: str) -> str:
    parts = [area, window.get("label", ""), state, window.get("track", "")]

    return board.SEPARATOR.join(part for part in parts if part)


def status(area: str) -> int:
    for stored in board.load_all(area):
        windows = stored.get("windows", [])
        blocks_by_session = {session: open_windows(session) for session in {window["session_id"] for window in windows}}

        for window in windows:
            state = tab_state(pane_states(window, blocks_by_session[window["session_id"]]))
            print(window_line(stored.get("area", ""), window, state))

    return 0


def parse_open(arguments: list[str]) -> tuple[argparse.Namespace | None, list[str]]:
    if "--" not in arguments:
        return None, []

    separator = arguments.index("--")
    fixed = argparse.ArgumentParser(prog="sessions.py open", add_help=False)
    fixed.add_argument("folder")
    fixed.add_argument("label")
    fixed.add_argument("--track", default="")
    options, unknown = fixed.parse_known_args(arguments[:separator])

    return (None, []) if unknown else (options, arguments[separator + 1 :])


def open_command(arguments: list[str]) -> int:
    options, command = parse_open(arguments)

    if options is None or not options.label.strip() or not command:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    if not os.path.isdir(options.folder):
        print("not a folder: " + options.folder, file=sys.stderr)
        return USAGE_STATUS

    return open_window(os.path.realpath(options.folder), options.label, options.track, command)


def main(arguments: list[str]) -> int:
    command, rest = (arguments[0], arguments[1:]) if arguments else ("", [])

    if command == "open":
        return open_command(rest)

    if command == "status" and not rest:
        return status("")

    if command == "status" and len(rest) == 1 and board.area_slug(rest[0]):
        return status(rest[0])

    print(USAGE, file=sys.stderr)

    return USAGE_STATUS


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
