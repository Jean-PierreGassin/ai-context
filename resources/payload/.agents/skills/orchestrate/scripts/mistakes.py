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
    fields = {**{name: [] for name in board.LIST_FIELDS}, "title": options.what, "next": "a check that catches it"}

    def add(stored: dict) -> str:
        track_id = board.free_mistake_id(stored, options.track)
        board.merge_track(stored, options.area, track_id, fields)
        board.find_track(stored, track_id)[board.MISTAKE_FIELD] = True

        return track_id

    print(board.store(options.area).update(add))

    return 0


def check_problem(command: list[str], mistake: str, fix: str, says: str) -> str:
    check_timeout_seconds = 900

    if says in " ".join(command):
        return "--says repeats the check's own command, which it prints even when it cannot run"

    try:
        on_mistake, on_fix = (
            subprocess.run(command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=check_timeout_seconds, check=False)
            for folder in (mistake, fix)
        )
    except (OSError, subprocess.TimeoutExpired):
        return "could not run " + command[0]

    if not on_mistake.returncode or says not in on_mistake.stdout:
        return "the check does not fail on the mistake with: " + says

    return "the check fails on the fix" if on_fix.returncode else ""


def settle(stored: dict, track_id: str) -> None:
    track = board.find_track(stored, track_id)

    if any(track.get(field) for field in board.LIST_FIELDS):
        del track[board.MISTAKE_FIELD]
        track.update(next="", note="")
    else:
        board.remove_track(stored, track_id)


def close(options: argparse.Namespace) -> int:
    track = board.find_track(board.store(options.area).load(), options.track) if board.board_exists(options.area) else None
    is_open = bool(track and track.get(board.MISTAKE_FIELD))
    problem = check_problem(options.check, options.mistake, options.fix, options.says) if is_open else "no open mistake " + options.track + " on the " + options.area + " board"

    if problem:
        print("mistakes: " + problem, file=sys.stderr)
        return 1

    board.store(options.area).update(lambda stored: settle(stored, options.track))
    print(options.track + " closed: the check catches the mistake and passes the fix")

    return 0


def main(arguments: list[str]) -> int:
    options = argparse.ArgumentParser(description="Keep a correction, revert or fix after merge open on the board until a check catches it.")
    commands = options.add_subparsers(dest="command", required=True)
    recording = commands.add_parser("record", help="put a mistake on the board and print its id")
    closing = commands.add_parser("close", help="take it off once a check fails on the mistake and passes on the fix")

    for command, track_help in ((recording, "the track the mistake was made on"), (closing, "the id that record printed")):
        command.add_argument("area", type=board.area_name)
        command.add_argument("track", help=track_help)

    recording.add_argument("what", help="one line: what went wrong")
    closing.add_argument("--mistake", required=True, help="checkout that still has the mistake")
    closing.add_argument("--fix", required=True, help="checkout with the fix")
    closing.add_argument("--says", required=True, help="text the check prints when it catches the mistake")
    closing.add_argument("check", nargs="+", help="the check's command, after --")
    chosen = options.parse_args(arguments)

    return record(chosen) if chosen.command == "record" else close(chosen)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
