#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import itertools
import json
import os
import pathlib
import re
import sys
import time
from typing import Any

INSTALL_ROOT_DEPTH = 4
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))

locations = importlib.import_module("agent_hooks.locations")
state = importlib.import_module("agent_hooks.state")

STATE_NAME = "orchestrate"
BOARD_NAME = "board"
NOT_SLUG = re.compile(r"[^a-z0-9]+")
PATH_FIELDS = ("worktrees", "scratch")
LIST_FIELDS = (*PATH_FIELDS, "pull_requests")
TEXT_FIELDS = ("title", "note")
OUTCOMES = ("done", "blocked", "failed")
SEPARATOR = " | "
MISTAKE_FIELD = "is_mistake"


def boards_directory() -> pathlib.Path:
    return locations.state_directory(STATE_NAME) / "boards"


def area_slug(area: str) -> str:
    return NOT_SLUG.sub("-", area.lower()).strip("-")


def store(area: str) -> state.JsonStore:
    return state.JsonStore(STATE_NAME, BOARD_NAME, boards_directory() / area_slug(area))


def load_all(area: str = "") -> list[dict[str, Any]]:
    paths = sorted(boards_directory().glob((area_slug(area) if area else "*") + "/" + BOARD_NAME + ".json"))
    boards = [json.loads(path.read_text()) for path in paths]

    return sorted(boards, key=lambda board: board.get("area", ""))


def find_track(board: dict[str, Any], track_id: str) -> dict[str, Any] | None:
    return next((track for track in board.get("tracks", []) if track.get("id") == track_id), None)


def free_mistake_id(board: dict[str, Any], track_id: str) -> str:
    first = track_id + " check"
    numbered = (first + " " + str(number) for number in itertools.count(2))

    return next(candidate for candidate in itertools.chain([first], numbered) if find_track(board, candidate) is None)


def merge_track(board: dict[str, Any], area: str, track_id: str, fields: dict[str, Any]) -> None:
    board.setdefault("area", area)
    track = find_track(board, track_id)

    if track is None:
        track = {"id": track_id}
        board.setdefault("tracks", []).append(track)

    for name in LIST_FIELDS:
        track[name] = list(dict.fromkeys(track.get(name, []) + fields[name]))

    track.update({name: fields[name] for name in TEXT_FIELDS if fields[name]})
    track["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")


def remove_track(board: dict[str, Any], track_id: str) -> bool:
    track = find_track(board, track_id)

    if track is None:
        return False

    board["tracks"].remove(track)

    return True


def result_text(result: dict[str, Any]) -> str:
    return result["outcome"] + ": " + result["line"] if result else ""


def track_line(track: dict[str, Any]) -> str:
    parts = [track["id"], track.get("title", ""), ", ".join(track.get("pull_requests", [])), track.get("note", ""), result_text(track.get("result") or {})]

    return "  " + SEPARATOR.join(part for part in parts if part)


def tab_owner(window: dict[str, Any]) -> str:
    user_tab = "user's tab"

    return user_tab if window.get("adopted") else window.get("track", "")


def tab_line(window: dict[str, Any]) -> str:
    parts = ["tab " + window.get("label", ""), tab_owner(window), "-s " + window["session_id"] + " -w " + window["window_id"]]

    return "  " + SEPARATOR.join(part for part in parts if part)


def show(area: str) -> int:
    for board in load_all(area):
        print(board.get("area", ""))

        for track in board.get("tracks", []):
            print(track_line(track))

        for window in board.get("windows", []):
            print(tab_line(window))

    return 0


def track_command(options: argparse.Namespace) -> int:
    fields = {name: getattr(options, name) for name in (*LIST_FIELDS, *TEXT_FIELDS)}
    fields.update({name: [os.path.realpath(path) for path in fields[name]] for name in PATH_FIELDS})
    store(options.area).update(lambda board: merge_track(board, options.area, options.track, fields))

    return 0


def record_result(board: dict[str, Any], track_id: str, result: dict[str, str]) -> bool:
    track = find_track(board, track_id)

    if track is None:
        return False

    track["result"] = result

    return True


def board_exists(area: str) -> bool:
    return bool(load_all(area))


def report_command(options: argparse.Namespace) -> int:
    result = {"outcome": options.outcome, "line": " ".join(options.line.split()), "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}

    if board_exists(options.area) and store(options.area).update(lambda board: record_result(board, options.track, result)):
        return 0

    print("no track " + options.track + " on the " + options.area + " board", file=sys.stderr)

    return 1


def drop_command(options: argparse.Namespace) -> int:
    area_store = store(options.area)
    track = find_track(area_store.load(), options.track)

    if track and track.get(MISTAKE_FIELD):
        print(options.track + " stays on the board until mistakes.py close proves a check catches it", file=sys.stderr)
        return 1

    if track and area_store.update(lambda board: remove_track(board, options.track)):
        return 0

    print("no track " + options.track + " on the " + options.area + " board", file=sys.stderr)

    return 1


def area_name(area: str) -> str:
    if not area_slug(area):
        raise argparse.ArgumentTypeError("an area needs a name with a letter or digit")

    return area


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(description="Keep the orchestrator's per-area boards.")
    subcommands = commands.add_subparsers(dest="command", required=True)
    track = subcommands.add_parser("track", help="add a track or add to one")
    track.add_argument("area", type=area_name)
    track.add_argument("track")
    track.add_argument("--title", default="")
    track.add_argument("--note", default="")
    track.add_argument("--worktree", dest="worktrees", action="append", default=[])
    track.add_argument("--scratch", action="append", default=[])
    track.add_argument("--pr", dest="pull_requests", action="append", default=[])
    show_parser = subcommands.add_parser("show", help="print every track and open tab, or one area's")
    show_parser.add_argument("area", nargs="?", type=area_name)
    report = subcommands.add_parser("report", help="record a session's one-line result on its track")
    report.add_argument("area", type=area_name)
    report.add_argument("track")
    report.add_argument("outcome", choices=OUTCOMES)
    report.add_argument("line")
    drop = subcommands.add_parser("drop", help="remove a track")
    drop.add_argument("area", type=area_name)
    drop.add_argument("track")

    return commands


def main(arguments: list[str]) -> int:
    options = parser().parse_args(arguments)
    commands = {"track": track_command, "report": report_command, "drop": drop_command, "show": lambda chosen: show(chosen.area or "")}

    return commands[options.command](options)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
