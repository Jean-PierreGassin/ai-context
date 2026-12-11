#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import pathlib
import subprocess
import sys

SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")


def record(options: argparse.Namespace) -> int:
    fields = {**{name: [] for name in board.LIST_FIELDS}, "title": options.what, "note": "Next: a check that catches it"}

    def add(stored: dict) -> None:
        board.merge_track(stored, options.area, board.mistake_track(options.track), fields)
        board.find_track(stored, board.mistake_track(options.track))[board.MISTAKE_FIELD] = True

    board.store(options.area).update(add)

    return 0


def check_problem(command: list[str], mistake: str, fix: str) -> str:
    check_timeout_seconds = 900

    try:
        on_mistake, on_fix = (subprocess.run(command, cwd=folder, capture_output=True, stdin=subprocess.DEVNULL, timeout=check_timeout_seconds, check=False).returncode for folder in (mistake, fix))
    except (OSError, subprocess.TimeoutExpired):
        return "could not run " + command[0]

    if not on_mistake:
        return "the check passes on the mistake, so it would not catch it"

    return "the check fails on the fix" if on_fix else ""


def close(options: argparse.Namespace) -> int:
    track_id = board.mistake_track(options.track)
    is_open = board.board_exists(options.area) and board.find_track(board.store(options.area).load(), track_id)
    problem = check_problem(options.check, options.mistake, options.fix) if is_open else "no open mistake for " + options.track + " on the " + options.area + " board"

    if problem:
        print("mistakes: " + problem, file=sys.stderr)
        return 1

    board.store(options.area).update(lambda stored: board.remove_track(stored, track_id))
    print(track_id + " closed: the check catches the mistake and passes the fix")

    return 0


def main(arguments: list[str]) -> int:
    options = argparse.ArgumentParser(description="Keep a correction, revert or fix after merge open on the board until a check catches it.")
    commands = options.add_subparsers(dest="command", required=True)
    recording = commands.add_parser("record", help="put a mistake on the board")
    closing = commands.add_parser("close", help="take it off once a check fails on the mistake and passes on the fix")

    for command in (recording, closing):
        command.add_argument("area", type=board.area_name)
        command.add_argument("track")

    recording.add_argument("what", help="one line: what went wrong")
    closing.add_argument("--mistake", required=True, help="checkout that still has the mistake")
    closing.add_argument("--fix", required=True, help="checkout with the fix")
    closing.add_argument("check", nargs="+", help="the check's command, after --")
    chosen = options.parse_args(arguments)

    return record(chosen) if chosen.command == "record" else close(chosen)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
