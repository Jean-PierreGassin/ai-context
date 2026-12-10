#!/usr/bin/env python3
from __future__ import annotations

import datetime
import importlib
import pathlib
import re
import shutil
import signal
import sys
import time
from typing import Any

SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
sessions = importlib.import_module("sessions")
session_name = sessions.session_name

PANEL_LABEL = "Orchestrator board"
PANEL_RATIO_PERCENT = "35"
REFRESH_SECONDS = 5.0
NO_TAB = "no tab"
STATE_WIDTH = 8
CLEAR_SCREEN = "\033[H\033[2J"
RESET = "\033[0m"
BOLD = "\033[1m"
STYLES = {
    "blocked": ("●", "\033[31m"),
    "error": ("✖", "\033[31m"),
    "done": ("✓", "\033[32m"),
    "idle": ("○", "\033[33m"),
    "working": ("◐", "\033[34m"),
    sessions.RUNNING: ("◐", "\033[36m"),
}
QUIET_STYLE = ("–", "\033[2m")
ROW_ORDER = ("blocked", "error", "done", "idle", "working", sessions.RUNNING, sessions.UNKNOWN, sessions.NO_AGENT, sessions.CLOSED, sessions.RETIRED, NO_TAB)
COUNTED = (("need you", ("blocked", "error")), ("working", ("working", sessions.RUNNING)), ("done", ("done", "idle")))
USAGE = "usage: panel.py [--once] | panel.py open"
USAGE_STATUS = 2


def track_detail(track: dict[str, Any]) -> str:
    return board.track_line(track).strip()


def tab_track(window: dict[str, Any], tracks: dict[str, dict[str, Any]]) -> str:
    label = window.get("label", "")

    return window.get("track") or next((track_id for track_id in tracks if re.match(re.escape(track_id) + r"(?![A-Za-z0-9])", label)), "")


def unrecorded_tabs(boards: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    live = sessions.live_tabs() or {}
    recorded = {window["window_id"] for stored in boards for window in stored.get("windows", [])} | {sessions.own_window_id()}
    found: dict[str, list[dict[str, Any]]] = {}

    for area, tab in (sessions.new_tab(window_id, live_tab) for window_id, live_tab in live.items() if window_id not in recorded):
        found.setdefault(board.area_slug(area), []).append(tab) if area else None

    return found


def area_rows(stored: dict[str, Any]) -> list[tuple[str, str]]:
    tracks = {track["id"]: track for track in stored.get("tracks", [])}
    tabs = [(sessions.tab_state(panes), window, tab_track(window, tracks)) for window, panes in sessions.windows_with_panes(stored.get("windows", []))]
    tabs += [(sessions.RETIRED, window, tab_track(window, tracks)) for window in stored.get("retired", [])]
    shown_tracks = {track_id for _, _, track_id in tabs}
    rows = [(state, board.SEPARATOR.join(part for part in (window.get("label", ""), board.USER_TAB if window.get("adopted") else "", track_detail(tracks[track_id]) if track_id in tracks else track_id) if part)) for state, window, track_id in tabs]
    rows += [(NO_TAB, track_detail(track)) for track_id, track in tracks.items() if track_id not in shown_tracks]

    return sorted(rows, key=lambda row: ROW_ORDER.index(row[0]) if row[0] in ROW_ORDER else len(ROW_ORDER))


def row_line(state: str, text: str, width: int, colour: bool) -> str:
    symbol, style = STYLES.get(state, QUIET_STYLE)
    plain = "  " + symbol + " " + state.ljust(STATE_WIDTH) + " " + text
    shown = plain[:width]

    return style + shown[:2 + len(symbol) + 1 + STATE_WIDTH] + RESET + shown[2 + len(symbol) + 1 + STATE_WIDTH :] if colour else shown


def frame(width: int, colour: bool) -> list[str]:
    boards = board.load_all()
    unrecorded = unrecorded_tabs(boards)
    areas = [(stored.get("area", ""), area_rows({**stored, "windows": [*stored.get("windows", []), *unrecorded.get(board.area_slug(stored.get("area", "")), [])]})) for stored in boards]
    states = [state for _, rows in areas for state, _ in rows]
    counts = [str(sum(1 for state in states if state in counted)) + " " + name for name, counted in COUNTED]
    header = board.SEPARATOR.join(["Board", *counts, datetime.datetime.now().strftime("%H:%M")])
    lines = [(BOLD + header[:width] + RESET) if colour else header[:width]]

    for area, rows in areas:
        lines.append((BOLD + area[:width] + RESET) if colour else area[:width])
        lines += [row_line(state, text, width, colour) for state, text in rows]

    return lines


def pane_width() -> int:
    return shutil.get_terminal_size((sys.maxsize, 0)).columns


def draw_forever() -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    try:
        while True:
            print(CLEAR_SCREEN + "\n".join(frame(pane_width(), sys.stdout.isatty())), end="", flush=True)
            time.sleep(REFRESH_SECONDS)
    except KeyboardInterrupt:
        return 0


def panel_open(session: str, window: str) -> bool:
    listing = session_name.rex_json("window", "ls", "-s", session, "--json").get("windows") or []
    labels = [block.get("label") for listed in listing if listed.get("window_id") == window for layer in listed.get("layers") or [] for block in layer.get("blocks") or []]

    return PANEL_LABEL in labels


def open_panel() -> int:
    whoami = session_name.rex_json("whoami", "--json")
    session, window = str(whoami.get("session_id") or ""), str(whoami.get("window_id") or "")

    if not session or not window:
        print("panel.py open: run it from the orchestrator's Rex tab", file=sys.stderr)
        return 1

    if panel_open(session, window):
        return 0

    command = ["split", "-s", session, "-w", window, "--focus=false", "--ratio", PANEL_RATIO_PERCENT, "--label", PANEL_LABEL, "--", sys.executable, str(SCRIPT_PATH)]
    opened = session_name.run_rex(*command)

    if opened is None or opened.returncode != 0:
        print("panel.py open: rex split failed" + (": " + opened.stderr.strip() if opened else ""), file=sys.stderr)
        return 1

    return 0


def main(arguments: list[str]) -> int:
    if arguments == ["open"]:
        return open_panel()

    if arguments == ["--once"]:
        print("\n".join(frame(pane_width(), sys.stdout.isatty())))
        return 0

    if arguments:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    return draw_forever()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
