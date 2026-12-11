#!/usr/bin/env python3
from __future__ import annotations

import datetime
import importlib
import json
import os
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
intake = importlib.import_module("intake")
session_name = sessions.session_name

PANEL_LABEL = "Orchestrator board"
PANEL_RATIO_PERCENT = "30"
REFRESH_SECONDS = 5.0
NO_TAB = "no tab"
CLEAR_SCREEN = "\033[H\033[2J\033[3J"
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
STYLES = {
    "blocked": ("●", RED),
    "error": ("✖", RED),
    "done": ("✓", "\033[32m"),
    "idle": ("○", "\033[33m"),
    "working": ("◐", "\033[34m"),
    sessions.RUNNING: ("◐", "\033[36m"),
}
QUIET_STYLE = ("–", DIM)
ROW_ORDER = ("blocked", "error", "done", "idle", "working", sessions.RUNNING, sessions.UNKNOWN, sessions.NO_AGENT, sessions.CLOSED, sessions.RETIRED, NO_TAB)
COLUMNS = ("STATE", "TAB", "OWNER", "TICKET", "PR", "NEXT")
INDENT = "  "
NEXT_FLOOR = 16
GAP = "  "
ELLIPSIS = "…"
NEEDS_YOU = "needs you"
DEFAULT_LABEL = re.compile(r"Window [0-9a-f]{8}")
TITLE_METHOD = "title"
CHAT_SHARE_FLOOR = 0.5
RATIO_DECIMALS = 3
DETAIL_SEPARATOR = " · "
DETAIL_COLUMNS = ("OWNER", "TICKET", "PR")
SECONDS_PER_MINUTE = 60
MINUTES_PER_HOUR = 60
USAGE = "usage: panel.py [--once] | panel.py open"
USAGE_STATUS = 2


def tab_track(window: dict[str, Any], tracks: dict[str, dict[str, Any]]) -> str:
    label = window.get("label", "")

    return window.get("track") or next((track_id for track_id in tracks if re.match(re.escape(track_id) + r"(?![A-Za-z0-9])", label)), "")


def unrecorded_tabs(boards: list[dict[str, Any]], live: dict[str, tuple[str, str, dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    recorded = {window["window_id"] for stored in boards for window in stored.get("windows", [])} | {sessions.own_window_id()}
    found: dict[str, list[dict[str, Any]]] = {}

    for area, tab in (sessions.new_tab(window_id, live_tab) for window_id, live_tab in live.items() if window_id not in recorded):
        found.setdefault(board.area_slug(area), []).append(tab) if area else None

    return found


def track_cells(track: dict[str, Any] | None) -> dict[str, str]:
    if not track:
        return {}

    pull_requests = ", ".join(re.sub(r"^[^/]+/", "", pull_request) for pull_request in track.get("pull_requests", []))

    return {"TICKET": track["id"], "PR": pull_requests, "NEXT": track.get("note") or board.result_text(track.get("result") or {})}


def terminal_title(session: str, blocks: list[str]) -> str:
    titles = (str(session_name.rex_json("block", "call", "-s", session, "-b", block, TITLE_METHOD).get("title") or "") for block in blocks)

    return next((title for title in titles if title), "")


def tab_name(window: dict[str, Any], live: dict[str, tuple[str, str, dict[str, Any]]]) -> str:
    session, _, listed = live.get(window["window_id"], ("", "", {}))
    label = str(listed.get("label") or window.get("label", "")) if session else window.get("label", "")

    return (terminal_title(session, sessions.window_blocks(listed)) or label) if session and DEFAULT_LABEL.fullmatch(label) else label


def latest_message(window: dict[str, Any], live: dict[str, tuple[str, str, dict[str, Any]]]) -> str:
    session, _, listed = live.get(window["window_id"], ("", "", {}))
    records = [record for block in sessions.window_blocks(listed) for record in sessions.status_answer(session, block).get("records") or [] if isinstance(record, dict)] if session else []

    return str(max(records, key=lambda record: str(record.get("updated_at") or "")).get("msg") or "") if records else ""


def area_rows(stored: dict[str, Any], live: dict[str, tuple[str, str, dict[str, Any]]]) -> list[dict[str, str]]:
    tracks = {track["id"]: track for track in stored.get("tracks", [])}
    tabs = [(state, window) for window, panes in sessions.windows_with_panes(stored.get("windows", [])) for state in [sessions.tab_state(panes)] if not (state == sessions.CLOSED and window.get("adopted"))]
    tabs += [(sessions.RETIRED, window) for window in stored.get("retired", [])]
    rows = [{"state": state, "TAB": tab_name(window, live), "OWNER": "" if window.get("adopted") else "agent", **tab_cells(window, tracks, live)} for state, window in tabs]
    shown_tracks = {row.get("TICKET") for row in rows}
    rows += [{"state": NO_TAB, "TAB": track.get("title", ""), **track_cells(track)} for track_id, track in tracks.items() if track_id not in shown_tracks]

    return rows


def tab_cells(window: dict[str, Any], tracks: dict[str, dict[str, Any]], live: dict[str, tuple[str, str, dict[str, Any]]]) -> dict[str, str]:
    cells = track_cells(tracks.get(tab_track(window, tracks)))

    return cells if cells.get("NEXT") else {**cells, "NEXT": latest_message(window, live)}


def state_cell(state: str) -> str:
    return STYLES.get(state, QUIET_STYLE)[0] + " " + state


def fit(text: str, width: int) -> str:
    return text if len(text) <= width else text[: max(width - 1, 0)] + ELLIPSIS


def cell_style(column: str, row: dict[str, str]) -> str:
    if column == "STATE":
        return STYLES.get(row["state"], QUIET_STYLE)[1]

    if column == "NEXT" and row.get("NEXT", "").startswith(NEEDS_YOU):
        return BOLD + RED

    return DIM if column == "OWNER" else ""


def padded(cells: list[str], widths: list[int]) -> list[str]:
    return [cell.ljust(column_width) for cell, column_width in zip(cells[:-1], widths)] + cells[-1:]


def row_line(row: dict[str, str], columns: list[str], widths: dict[str, int], width: int, colour: bool) -> str:
    cells = [fit(row.get(column, ""), widths[column]) for column in columns]
    plain = GAP.join(padded(cells, [widths[column] for column in columns])).rstrip()

    if not colour or len(plain) > width:
        return plain[:width]

    painted = [cell_style(column, row) + cell + RESET if cell and cell_style(column, row) else cell for column, cell in zip(columns, cells)]
    padding = [" " * (widths[column] - len(cell)) for column, cell in zip(columns, cells)]

    return GAP.join(padded([text + space for text, space in zip(painted, padding)], [0] * len(columns))).rstrip()


def stacked_lines(rows: list[dict[str, str]], width: int, colour: bool) -> list[list[str]]:
    state_width = max(len(state_cell(row["state"])) for row in rows) + len(GAP)
    text_width = max(width - state_width, 0)
    shown = []

    for row in rows:
        state = state_cell(row["state"]).ljust(state_width)
        name = fit(row.get("TAB", ""), text_width)
        detail = fit(DETAIL_SEPARATOR.join(row[column] for column in (*DETAIL_COLUMNS, "NEXT") if row.get(column)), text_width)
        first = (cell_style("STATE", row) + state.rstrip() + RESET + state[len(state.rstrip()):] + BOLD + name + RESET) if colour else (state + name)[:width]
        second = " " * state_width + (DIM + detail + RESET if colour else detail) if detail and text_width else ""
        shown.append([first, second] if second else [first])

    return shown


def row_lines(rows: list[dict[str, str]], width: int, colour: bool) -> list[list[str]]:
    table = [{**row, "STATE": state_cell(row["state"])} for row in rows]
    columns = [column for column in COLUMNS if any(row.get(column) for row in table)]
    widths = {column: max(len(row.get(column, "")) for row in table) for column in columns}
    fixed = sum(width_of for column, width_of in widths.items() if column != "NEXT") + len(GAP) * (len(columns) - 1)
    next_room = width - fixed

    if next_room < (NEXT_FLOOR if "NEXT" in widths else 0):
        return stacked_lines(rows, width, colour)

    widths.update({"NEXT": min(widths["NEXT"], next_room)} if "NEXT" in widths else {})

    return [[row_line(row, columns, widths, width, colour)] for row in table]


def row_rank(row: dict[str, str]) -> int:
    return ROW_ORDER.index(row["state"]) if row["state"] in ROW_ORDER else len(ROW_ORDER)


def age_text(seconds: float) -> str:
    minutes = int(seconds // SECONDS_PER_MINUTE)

    if minutes < 1:
        return "just now"

    return str(minutes) + "m ago" if minutes < MINUTES_PER_HOUR else str(minutes // MINUTES_PER_HOUR) + "h ago"


def counted(count: int, noun: str) -> str:
    return str(count) + " " + noun + "s" * (count != 1)


def watching_line(boards: list[dict[str, Any]], width: int, colour: bool) -> str:
    configured, _ = intake.sources()
    seen = intake.seen_store().path
    read = ", read " + age_text(time.time() - seen.stat().st_mtime) if seen.exists() else ", not read yet"
    pull_requests = {pull_request for stored in boards for track in stored.get("tracks", []) for pull_request in track.get("pull_requests", [])}
    parts = [*(["intake " + counted(len(configured), "source") + read] if configured else []), *([counted(len(pull_requests), "PR")] if pull_requests else [])]
    left = "watching" + GAP + (DETAIL_SEPARATOR.join(parts) or "nothing")
    clock = datetime.datetime.now().strftime("%H:%M")

    if not colour or len(left) + len(GAP) + len(clock) > width:
        return (left + GAP + clock)[:width]

    return DIM + left + " " * (width - len(left) - len(clock)) + clock + RESET


def area_groups(boards: list[dict[str, Any]], live: dict[str, tuple[str, str, dict[str, Any]]]) -> list[tuple[str, list[dict[str, str]]]]:
    unrecorded = unrecorded_tabs(boards, live)
    groups = [(stored.get("area", ""), sorted(area_rows({**stored, "windows": [*stored.get("windows", []), *unrecorded.get(board.area_slug(stored.get("area", "")), [])]}, live), key=row_rank)) for stored in boards]

    return sorted((group for group in groups if group[1]), key=lambda group: row_rank(group[1][0]))


def frame(width: int, colour: bool) -> list[str]:
    boards = board.load_all()
    groups = area_groups(boards, sessions.live_tabs() or {})
    rendered = iter(row_lines([row for _, rows in groups for row in rows], max(width - len(INDENT), 0), colour) if groups else [])
    lines = []

    for area, rows in groups:
        lines.append(BOLD + area[:width] + RESET if colour else area[:width])
        lines += [INDENT + line for _ in rows for line in next(rendered)]

    return [*(lines or ["Nothing on the boards yet"[:width]]), watching_line(boards, width, colour)]


def pane_width() -> int:
    return shutil.get_terminal_size((sys.maxsize, 0)).columns


def uses_colour() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def splits(node: dict[str, Any]) -> list[dict[str, Any]]:
    split = node.get("split")

    return [split, *splits(split.get("before") or {}), *splits(split.get("after") or {})] if split else []


def shown_size(block: str) -> int:
    size = session_name.rex_json("block", "call", "-b", block, "size")

    return int(size.get("rows") or 0) if size.get("desired") else 0


def fit_pane(shown_rows: int) -> None:
    block = os.environ.get("REX_BLOCK", "")
    view = session_name.rex_json("api", "call", "-s", block, "session.view") if block else {}
    layouts = [layer.get("layout") or {} for window in view.get("windows") or [] for layer in window.get("layers") or []]
    split = next((found for layout in layouts for found in splits(layout) if found.get("direction") == "vertical" and (found.get("after") or {}).get("block_id") == block and (found.get("before") or {}).get("block_id")), None)

    if not split:
        return

    chat_block = split["before"]["block_id"]
    chat_rows, pane_rows = (shown_size(measured) for measured in (chat_block, block))

    if not chat_rows or not pane_rows or pane_rows == shown_rows:
        return

    wanted = round(max(split["ratio"] - (shown_rows - pane_rows) / (chat_rows + pane_rows), CHAT_SHARE_FLOOR), RATIO_DECIMALS)

    if wanted == split["ratio"]:
        return

    resize = {"direction": "vertical", "before_block_id": chat_block, "after_block_id": block, "ratio": wanted}
    session_name.run_rex("api", "call", "-s", block, "session.resize_pane", json.dumps(resize))


def draw_forever() -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    try:
        while True:
            lines = frame(pane_width(), uses_colour())
            print(CLEAR_SCREEN + "\n".join(lines), end="", flush=True)
            fit_pane(len(lines))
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

    anchor = ["-b", os.environ["REX_BLOCK"]] if os.environ.get("REX_BLOCK") else []
    command = ["split", "-s", session, "-w", window, *anchor, "--split", "below", "--focus=false", "--ratio", PANEL_RATIO_PERCENT, "--label", PANEL_LABEL, "--", sys.executable, str(SCRIPT_PATH)]
    opened = session_name.run_rex(*command)

    if opened is None or opened.returncode != 0:
        print("panel.py open: rex split failed" + (": " + opened.stderr.strip() if opened else ""), file=sys.stderr)
        return 1

    return 0


def main(arguments: list[str]) -> int:
    if arguments == ["open"]:
        return open_panel()

    if arguments == ["--once"]:
        print("\n".join(frame(pane_width(), uses_colour())))
        return 0

    if arguments:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    return draw_forever()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
