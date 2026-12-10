#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime
import html
import importlib
import pathlib
import sys
from typing import Any

SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
sessions = importlib.import_module("sessions")
locations = importlib.import_module("agent_hooks.locations")

NEEDS_USER_STATES = frozenset({"blocked", "error", sessions.CLOSED})
NEEDS_USER_OUTCOMES = frozenset({"blocked", "failed"})
DEFAULT_STALE_HOURS = 4.0
ALREADY_BRIEFED_STATUS = 3
SECTIONS = ("Waiting on you", "Stale", "In flight", "Done")
PAGE_STYLE = "body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}li{margin:.3rem 0}"


def updated_at(track: dict[str, Any]) -> datetime.datetime:
    return datetime.datetime.strptime(track["updated_at"], "%Y-%m-%dT%H:%M:%S%z")


def tab_states(stored: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    windows = stored.get("windows", [])
    blocks_by_session = {session: sessions.open_windows(session) for session in {window["session_id"] for window in windows}}

    return [(window, sessions.tab_state(sessions.pane_states(window, blocks_by_session[window["session_id"]]))) for window in windows]


def section_of(track: dict[str, Any], state: str, stale_before: datetime.datetime) -> str:
    outcome = (track.get("result") or {}).get("outcome", "")

    if outcome in NEEDS_USER_OUTCOMES:
        return "Waiting on you"

    if outcome == "done":
        return "Done"

    if state in NEEDS_USER_STATES:
        return "Waiting on you"

    return "Stale" if updated_at(track) < stale_before else "In flight"


def item_text(area: str, track: dict[str, Any], state: str) -> str:
    result_line = (track.get("result") or {}).get("line", "")
    parts = [area, track["id"], track.get("title", ""), ", ".join(track.get("pull_requests", [])), track.get("note", ""), state, result_line]

    return board.SEPARATOR.join(part for part in parts if part)


def track_states(tabs: list[tuple[dict[str, Any], str]]) -> dict[str, str]:
    by_track: dict[str, list[str]] = {}

    for window, state in tabs:
        by_track.setdefault(window.get("track", ""), []).append(state)

    return {track_id: sessions.most_urgent(states) for track_id, states in by_track.items() if track_id}


def sorted_items(stale_hours: float) -> dict[str, list[str]]:
    stale_before = datetime.datetime.now().astimezone() - datetime.timedelta(hours=stale_hours)
    sections: dict[str, list[str]] = {name: [] for name in SECTIONS}

    for stored in board.load_all():
        area = stored.get("area", "")
        tabs = tab_states(stored)
        states = track_states(tabs)
        track_ids = {track["id"] for track in stored.get("tracks", [])}

        for track in stored.get("tracks", []):
            state = states.get(track["id"], "")
            section = section_of(track, state, stale_before)
            sections[section].append(item_text(area, track, state))

        for window, state in tabs:
            if window.get("track") not in track_ids:
                section = "Waiting on you" if state in NEEDS_USER_STATES else "In flight"
                sections[section].append(sessions.window_line(area, window, state))

    return sections


def page(sections: dict[str, list[str]], made_at: datetime.datetime) -> str:
    parts = ["<!DOCTYPE html><meta charset=utf-8><title>Brief " + made_at.strftime("%Y-%m-%d") + "</title><style>" + PAGE_STYLE + "</style>"]
    parts.append("<h1>Brief, " + made_at.strftime("%A %d %B %H:%M") + "</h1>")

    for name, items in sections.items():
        parts.append("<h2>" + name + " (" + str(len(items)) + ")</h2><ul>" + "".join("<li>" + html.escape(item) + "</li>" for item in items) + "</ul>")

    return "".join(parts) + "\n"


def summary(sections: dict[str, list[str]]) -> str:
    return ", ".join(str(len(items)) + " " + name.lower() for name, items in sections.items())


def main(arguments: list[str]) -> int:
    options = argparse.ArgumentParser(description="Write the brief page from every board and print its path and a one-line summary.")
    options.add_argument("--stale-hours", type=float, default=DEFAULT_STALE_HOURS, help="hours without an update before a track counts as stale")
    options.add_argument("--once-a-day", action="store_true", help="print today's brief and exit 3 if one was already written today")
    chosen = options.parse_args(arguments)
    made_at = datetime.datetime.now().astimezone()
    briefs = locations.state_directory(board.STATE_NAME) / "briefs"
    written_today = sorted(briefs.glob("brief-" + made_at.strftime("%Y-%m-%d") + "-*.html"))

    if chosen.once_a_day and written_today:
        print(written_today[-1])
        return ALREADY_BRIEFED_STATUS

    sections = sorted_items(chosen.stale_hours)
    path = briefs / ("brief-" + made_at.strftime("%Y-%m-%d-%H%M") + ".html")
    contents = page(sections, made_at)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")
    print(path)
    print(summary(sections))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
