#!/usr/bin/env python3
from __future__ import annotations

import datetime
import importlib
import json
import os
import pathlib
import re
import select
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
state = importlib.import_module("agent_hooks.state")
session_name = sessions.session_name

PANEL_LABEL = "Orchestrator board"
NO_TAB = "no tab"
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
URGENT = "urgent"
ACTIVE = "active"
IDLE = "idle"
QUEUED = "queued"
FINISHED = "finished"
YOURS_IDLE = "yours idle"
LISTED_GROUPS = (URGENT, ACTIVE, IDLE, QUEUED)
GAP = "  "
PROGRESS = ("DONE", "NOW", "NEXT")
NEEDS = "NEEDS"
FRAME_LINES_AROUND_ROWS = 6
FEWEST_SLOTS = 6
MARGIN = " "
AREA_WIDTH = 12
MINUTES_PER_HOUR = 60
UNKNOWN_WIDTH = sys.maxsize
DETAIL_SEPARATOR = " · "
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

    pull_requests = " ".join("#" + pull_request.rsplit("#", 1)[-1] for pull_request in track.get("pull_requests", []))
    result = board.latest_report(track)
    changed = [stamp for stamp in (changed_seconds(track.get("updated_at")), changed_seconds(result.get("at"))) if stamp]

    progress = {name.upper(): text for name, text in board.progress(track).items()}
    line = result.get("line", "")
    reported = {"DONE": board.cut(line, board.PROGRESS_LIMITS["done"])} if result.get("outcome") == "done" else {NEEDS: board.cut(progress[NEEDS] or line, board.PROGRESS_LIMITS["needs"])}

    return {"TICKET": track["id"], "TITLE": track.get("title", ""), "PR": pull_requests, **progress, **reported, "OUTCOME": result.get("outcome", ""), "CHANGED": str(max(changed, default=""))}


def changed_seconds(stamp: Any) -> float:
    return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z").timestamp() if isinstance(stamp, str) else 0


def terminal_title(session: str, blocks: list[str]) -> str:
    title_method = "title"
    titles = (str(session_name.rex_json("block", "call", "-s", session, "-b", block, title_method).get("title") or "") for block in blocks)

    return next((title for title in titles if title), "")


def tab_name(window: dict[str, Any], live: dict[str, tuple[str, str, dict[str, Any]]]) -> str:
    default_label = re.compile(r"Window [0-9a-f]{8}")
    session, _, listed = live.get(window["window_id"], ("", "", {}))
    label = str(listed.get("label") or window.get("label", "")) if session else window.get("label", "")

    return (terminal_title(session, sessions.window_blocks(listed)) or label) if session and default_label.fullmatch(label) else label


def latest_message(window: dict[str, Any], live: dict[str, tuple[str, str, dict[str, Any]]]) -> str:
    session, _, listed = live.get(window["window_id"], ("", "", {}))
    records = [record for block in sessions.window_blocks(listed) for record in sessions.status_answer(session, block).get("records") or [] if isinstance(record, dict)] if session else []

    return str(max(records, key=lambda record: str(record.get("updated_at") or "")).get("msg") or "") if records else ""


def area_rows(stored: dict[str, Any], live: dict[str, tuple[str, str, dict[str, Any]]]) -> list[dict[str, str]]:
    ended = (sessions.CLOSED, sessions.RETIRED)
    area = stored.get("area", "")
    tracks = {track["id"]: track for track in stored.get("tracks", [])}
    tabs = [(state, window) for window, panes in sessions.windows_with_panes(stored.get("windows", [])) for state in [sessions.tab_state(panes)] if not (state == sessions.CLOSED and window.get("adopted"))]
    tabs += [(sessions.RETIRED, window) for window in stored.get("retired", [])]
    ended_tracks = {tab_track(window, tracks): "tab " + state for state, window in tabs if state in ended and tab_track(window, tracks) in tracks}
    kept = [(state, window) for state, window in tabs if state not in ended or tab_track(window, tracks) not in tracks]
    rows = [{"state": state, "AREA": area, "TAB": tab_name(window, live), "OWNER": "you" if window.get("adopted") else "agent", **tab_cells(state, window, tracks, live)} for state, window in kept]
    shown_tracks = {row.get("TICKET") for row in rows}
    rows += [{"state": NO_TAB, "AREA": area, "TAB": track.get("title") or track_id, "ENDED": ended_tracks.get(track_id, ""), **track_cells(track)} for track_id, track in tracks.items() if track_id not in shown_tracks]

    return rows


def tab_cells(state: str, window: dict[str, Any], tracks: dict[str, dict[str, Any]], live: dict[str, tuple[str, str, dict[str, Any]]]) -> dict[str, str]:
    track = tracks.get(tab_track(window, tracks))
    cells = track_cells(track) if track else {"TICKET": window.get("track", "")}
    is_stuck = state in ("blocked", "error")
    background_only = window.get("adopted") and not is_stuck

    if is_stuck and not cells.get(NEEDS):
        return {**cells, NEEDS: board.cut(latest_message(window, live), board.PROGRESS_LIMITS["needs"])}

    return cells if any(cells.get(name) for name in (*PROGRESS, NEEDS)) or background_only else {**cells, "NOW": board.cut(latest_message(window, live), board.PROGRESS_LIMITS["now"])}


def row_group(row: dict[str, str]) -> str:
    state, outcome = row["state"], row.get("OUTCOME", "")

    if row.get(NEEDS) or state in ("blocked", "error") or outcome in ("blocked", "failed"):
        return URGENT

    if state in (sessions.CLOSED, sessions.RETIRED) or (state in (NO_TAB, "idle", "done") and outcome == "done"):
        return FINISHED

    if state in ("working", sessions.RUNNING, sessions.UNKNOWN):
        return ACTIVE

    if row.get("OWNER") == "you":
        return YOURS_IDLE

    return QUEUED if state == NO_TAB and (any(row.get(name) for name in PROGRESS) or not row.get("ENDED")) else IDLE


def short_area(area: str) -> str:
    return board.cut(area, AREA_WIDTH)


def row_symbol(row: dict[str, str], group: str) -> tuple[str, str]:
    if group == URGENT:
        return STYLES[row["state"]] if row["state"] in ("blocked", "error") else STYLES["blocked"]

    return STYLES["idle"] if group == IDLE and row["state"] != NO_TAB else STYLES.get(row["state"], QUIET_STYLE)


def row_title(row: dict[str, str]) -> str:
    ticket = row.get("TICKET", "")

    return (row.get("TITLE") or "" if row.get("TAB") == ticket else row.get("TAB", "")) or ticket


def row_reference(row: dict[str, str]) -> str:
    ticket = row.get("TICKET", "")
    ticket_key = ticket if ticket and " " not in ticket and ticket not in row_title(row) else ""

    return " ".join(part for part in (ticket_key, row.get("PR", "")) if part)


def row_age(row: dict[str, str]) -> str:
    hours_per_day = 24
    changed = float(row.get("CHANGED") or 0)

    if not changed:
        return ""

    minutes = int((time.time() - changed) // intake.SECONDS_PER_MINUTE)
    hours = minutes // MINUTES_PER_HOUR

    if minutes < 1:
        return "now"

    return str(minutes) + "m" if not hours else str(hours) + "h" if hours < hours_per_day else str(hours // hours_per_day) + "d"


def urgent_text(row: dict[str, str]) -> str:
    return "needs you: " + (row.get(NEEDS) or (row["state"] if row["state"] in ("blocked", "error") else row.get("OUTCOME", "")))


def progress_cells(row: dict[str, str]) -> dict[str, str]:
    whose = "you" if row.get("OWNER") == "you" else ""

    return {**{name: row.get(name, "") for name in PROGRESS}, "NOW": row.get("NOW") or row.get("ENDED") or whose}


def styled(parts: list[tuple[str, str]], colour: bool) -> str:
    kept = list(parts)

    while kept and not kept[-1][0].strip():
        kept.pop()

    kept[-1:] = [(text.rstrip(), style) for text, style in kept[-1:]]

    return "".join(style + text + RESET if colour and style and text else text for text, style in kept)


def item_cells(row: dict[str, str]) -> dict[str, str]:
    return {"TITLE": row_title(row), "AREA": short_area(row.get("AREA", "")), "REFERENCE": row_reference(row), "AGE": row_age(row), **(dict.fromkeys(PROGRESS, "") if row_group(row) == URGENT else progress_cells(row))}


def column_widths(rows: list[dict[str, str]], width: int) -> dict[str, int]:
    title_floor = 28
    urgent_floor = 28
    reference_width = 12
    dropped_first = ("AGE", "REFERENCE", "DONE", "AREA", "NEXT")
    cells = [item_cells(row) for row in rows]
    caps = {"AREA": AREA_WIDTH, "REFERENCE": reference_width, "AGE": width, **dict.fromkeys(PROGRESS, board.PROGRESS_LIMITS["now"])}
    columns = {name: size for name, cap in caps.items() if (size := min(max(len(cell[name]) for cell in cells), cap))}
    columns.update({name: max(size, len(name)) for name, size in columns.items() if name in PROGRESS})
    longest_title = max(len(cell["TITLE"]) for cell in cells)
    longest_urgent = max((len(urgent_text(row)) for row in rows if row_group(row) == URGENT), default=0)
    room = width - len(MARGIN) - len("● ")

    def space_taken() -> int:
        beside = sum(size + len(GAP) for name, size in columns.items() if name not in PROGRESS)
        progress = sum(size + len(GAP) for name, size in columns.items() if name in PROGRESS)

        return beside + max(progress, min(longest_urgent + len(GAP), urgent_floor))

    while columns and min(longest_title, title_floor) + space_taken() > room and any(name in columns for name in dropped_first):
        columns.pop(next(name for name in dropped_first if name in columns))

    title_width = min(longest_title, max(room - space_taken(), min(title_floor, room // 2)))

    if "NOW" in columns:
        columns["NOW"] = min(columns["NOW"], max(room - title_width - sum(size + len(GAP) for name, size in columns.items() if name != "NOW") - len(GAP), 1))

    return {"TITLE": title_width, **columns}


def item_line(row: dict[str, str], widths: dict[str, int], width: int, colour: bool) -> str:
    is_urgent = row_group(row) == URGENT
    symbol, symbol_style = row_symbol(row, row_group(row))
    cells = item_cells(row)
    parts = [(MARGIN, ""), (symbol, symbol_style), (" ", "")]

    for name, size in widths.items():
        if is_urgent and name in PROGRESS:
            continue

        text = board.cut(cells[name], size)
        parts += [(text.rjust(size) if name == "AGE" else text.ljust(size), "" if name in ("TITLE", "NOW") else DIM), (GAP, "")]

    if is_urgent:
        parts.append((board.cut(urgent_text(row), width - sum(len(text) for text, _ in parts)), BOLD + RED))

    return styled(parts, colour)


def headings_line(widths: dict[str, int], colour: bool) -> str:
    if not any(name in widths for name in PROGRESS):
        return ""

    parts = [(MARGIN + GAP, "")]

    for name, size in widths.items():
        parts.append((board.cut(name.lower() if name in PROGRESS else "", size).ljust(size) + GAP, DIM))

    return styled(parts, colour)


def listed_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    listed = [row for row in rows if row_group(row) in LISTED_GROUPS]
    area_rank: dict[str, int] = {}

    for row in listed:
        area_rank[row.get("AREA", "")] = min(area_rank.get(row.get("AREA", ""), len(LISTED_GROUPS)), LISTED_GROUPS.index(row_group(row)))

    area_order = {area: (rank, index) for index, (area, rank) in enumerate(area_rank.items())}

    return sorted(listed, key=lambda row: (LISTED_GROUPS.index(row_group(row)), area_order[row.get("AREA", "")]))


def item_lines(rows: list[dict[str, str]], width: int, colour: bool) -> list[str]:
    most_rows = 12
    listed = listed_rows(rows)
    shown = listed[:most_rows]

    if not shown:
        return ["", dim_line("Nothing on the boards yet" if not rows else "Nothing open", width, colour)]

    widths = column_widths(shown, width)
    more = [dim_line(GAP + "+" + str(len(listed) - len(shown)) + " more", width, colour)] if len(listed) > len(shown) else []

    return [headings_line(widths, colour), *(item_line(row, widths, width, colour) for row in shown), *more]


def folded_parts(rows: list[dict[str, str]]) -> list[str]:
    finished = sum(1 for row in rows if row_group(row) == FINISHED)
    yours_idle = sum(1 for row in rows if row_group(row) == YOURS_IDLE)

    return ["✓ " + str(finished) + " finished"] * bool(finished) + ["○ " + str(yours_idle) + " of yours idle"] * bool(yours_idle)


def dim_line(text: str, width: int, colour: bool) -> str:
    return styled([(MARGIN, ""), (board.cut(text, width - len(MARGIN)), DIM)], colour)


def header_line(rows: list[dict[str, str]], width: int, colour: bool) -> str:
    waiting = sum(1 for row in rows if row_group(row) == URGENT)
    counted_groups = ((URGENT, "needs you" if waiting == 1 else "need you", STYLES["blocked"]), (ACTIVE, "working", STYLES["working"]), (IDLE, "idle", STYLES["idle"]), (QUEUED, "queued", QUIET_STYLE))
    totals = [(name, symbol, style, sum(1 for row in rows if row_group(row) == group)) for group, name, (symbol, style) in counted_groups]
    parts = [("Board", BOLD), *((symbol + " " + str(count) + " " + name, style) for name, symbol, style, count in totals if count), (datetime.datetime.now().strftime("%H:%M"), DIM)]
    room = width - len(MARGIN)
    plain = GAP.join(text for text, _ in parts)

    if len(plain) > room:
        return styled([(MARGIN, ""), (board.cut(plain, room), "")], colour)

    spacing = GAP if width == UNKNOWN_WIDTH else " " * (room - len(plain) + len(GAP))
    counts_spaced = [piece for part in parts[:-1] for piece in ((GAP, ""), part)][1:]

    return styled([(MARGIN, ""), *counts_spaced, (spacing, ""), parts[-1]], colour)


def age_text(seconds: float) -> str:
    minutes = int(seconds // intake.SECONDS_PER_MINUTE)

    if minutes < 1:
        return "just now"

    return (str(minutes) + "m" if minutes < MINUTES_PER_HOUR else str(minutes // MINUTES_PER_HOUR) + "h") + " ago"


def read_age(times: list[Any]) -> str:
    if not all(isinstance(read_time, (int, float)) for read_time in times):
        return "not read yet"

    return age_text(time.time() - min(times))


def watching_text() -> str:
    configured, _ = intake.sources()
    reads = state.JsonStore(board.STATE_NAME, intake.READS_NAME, intake.intake_directory()).load()
    read_at = {key: record.get("read_at") for key, record in reads.items() if isinstance(record, dict)}
    keys_by_name: dict[str, list[str]] = {}

    for kind, arguments in configured:
        keys_by_name.setdefault(intake.source_name(kind, arguments), []).append(intake.source_key(kind, arguments))

    parts = [name + " " + read_age([read_at.get(key) for key in keys]) for name, keys in keys_by_name.items()]

    return "watching " + ", ".join(parts) if parts else ""


def footer_line(rows: list[dict[str, str]], width: int, colour: bool) -> str:
    return dim_line(DETAIL_SEPARATOR.join(part for part in (*folded_parts(rows), watching_text()) if part), width, colour)


def steady_slots(needed: int, current: int) -> int:
    spare = 3
    roomy = max(needed + spare, FEWEST_SLOTS)

    return roomy if needed > current else current


def frame(width: int, colour: bool, current_slots: int = FEWEST_SLOTS, height: int = 0) -> tuple[list[str], int]:
    boards = board.load_all()
    live = sessions.live_tabs() or {}
    unrecorded = unrecorded_tabs(boards, live)
    rows = [row for stored in boards for row in area_rows({**stored, "windows": [*stored.get("windows", []), *unrecorded.get(board.area_slug(stored.get("area", "")), [])]}, live)]
    headings, *items = item_lines(rows, width, colour)
    slots = steady_slots(len(items), current_slots)
    drawn_slots = min(slots, height - FRAME_LINES_AROUND_ROWS) if height else slots
    padding = [""] * max(drawn_slots - len(items), 0)

    return ["", header_line(rows, width, colour), headings, *items, *padding, "", footer_line(rows, width, colour), ""], slots


def pane_width() -> int:
    return shutil.get_terminal_size((UNKNOWN_WIDTH, 0)).columns or UNKNOWN_WIDTH


def uses_colour() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def splits(node: dict[str, Any]) -> list[dict[str, Any]]:
    split = node.get("split")

    return [split, *splits(split.get("before") or {}), *splits(split.get("after") or {})] if split else []


def shown_size(block: str) -> int:
    size = session_name.rex_json("block", "call", "-b", block, "size")

    return int(size.get("rows") or 0) if size.get("desired") else 0


def fit_pane(shown_rows: int) -> None:
    chat_share_floor = 0.5
    ratio_decimals = 3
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

    wanted = round(max(split["ratio"] - (shown_rows - pane_rows) / (chat_rows + pane_rows), chat_share_floor), ratio_decimals)

    if wanted == split["ratio"]:
        return

    resize = {"direction": "vertical", "before_block_id": chat_block, "after_block_id": block, "ratio": wanted}
    session_name.run_rex("api", "call", "-s", block, "session.resize_pane", json.dumps(resize))


def wait_for_refresh(wake_reader: int) -> None:
    refresh_seconds = 5.0
    wake_read_bytes = 64
    woken, _, _ = select.select([wake_reader], [], [], refresh_seconds)

    if woken:
        os.read(wake_reader, wake_read_bytes)


def draw_forever() -> int:
    clear_screen = "\033[H\033[2J\033[3J"
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    wake_reader, wake_writer = os.pipe()
    os.set_blocking(wake_writer, False)
    signal.set_wakeup_fd(wake_writer)
    signal.signal(signal.SIGWINCH, lambda *_: None)

    slots = FEWEST_SLOTS

    try:
        while True:
            height = shutil.get_terminal_size((UNKNOWN_WIDTH, 0)).lines
            lines, slots = frame(pane_width(), uses_colour(), slots, height)
            print(clear_screen + "\n".join(lines[:height] if height else lines), end="", flush=True)
            fit_pane(slots + FRAME_LINES_AROUND_ROWS)
            wait_for_refresh(wake_reader)
    except KeyboardInterrupt:
        return 0


def panel_open(session: str, window: str) -> bool:
    listing = session_name.rex_json("window", "ls", "-s", session, "--json").get("windows") or []
    labels = [block.get("label") for listed in listing if listed.get("window_id") == window for layer in listed.get("layers") or [] for block in layer.get("blocks") or []]

    return PANEL_LABEL in labels


def open_panel() -> int:
    panel_ratio_percent = "30"
    whoami = session_name.rex_json("whoami", "--json")
    session, window = str(whoami.get("session_id") or ""), str(whoami.get("window_id") or "")

    if not session or not window:
        print("panel.py open: run it from the orchestrator's Rex tab", file=sys.stderr)
        return 1

    if panel_open(session, window):
        return 0

    anchor = ["-b", os.environ["REX_BLOCK"]] if os.environ.get("REX_BLOCK") else []
    moved_folders = [part for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME") if os.environ.get(name) for part in ("--env", name)]
    command = ["split", "-s", session, "-w", window, *anchor, *moved_folders, "--split", "below", "--focus=false", "--ratio", panel_ratio_percent, "--label", PANEL_LABEL, "--", sys.executable, str(SCRIPT_PATH)]
    opened = session_name.run_rex(*command)

    if opened is None or opened.returncode != 0:
        print("panel.py open: rex split failed" + (": " + opened.stderr.strip() if opened else ""), file=sys.stderr)
        return 1

    return 0


def main(arguments: list[str]) -> int:
    if arguments == ["open"]:
        return open_panel()

    if arguments == ["--once"]:
        print("\n".join(frame(pane_width(), uses_colour())[0]))
        return 0

    if arguments:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    return draw_forever()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
