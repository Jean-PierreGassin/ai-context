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
cleanup = importlib.import_module("cleanup")
intake = importlib.import_module("intake")
trust = importlib.import_module("trust")
state = importlib.import_module("agent_hooks.state")
locations = importlib.import_module("agent_hooks.locations")

NEEDS_USER_STATES = frozenset({"blocked", "error", sessions.CLOSED})
DAY_SECONDS = 24 * 60 * 60


def updated_at(track: dict[str, Any]) -> datetime.datetime:
    return datetime.datetime.strptime(track["updated_at"], "%Y-%m-%dT%H:%M:%S%z")


def tab_states(stored: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    return [(window, sessions.tab_state(panes)) for window, panes in sessions.windows_with_panes(stored.get("windows", []))]


def updated_before(text: str, cutoff: datetime.datetime) -> bool:
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")) < cutoff
    except ValueError:
        return False


def is_green(details: dict[str, Any]) -> bool:
    green_conclusions = frozenset({"SUCCESS", "SKIPPED", "NEUTRAL"})
    checks = details.get("statusCheckRollup") or []

    return all((check.get("conclusion") or check.get("state") or "") in green_conclusions for check in checks)


def waiting_draft(track: dict[str, Any]) -> bool:
    draft_wait_hours = 24
    draft_fields = "state,isDraft,statusCheckRollup,updatedAt"
    cutoff = datetime.datetime.now().astimezone() - datetime.timedelta(hours=draft_wait_hours)
    viewed = [cleanup.pull_request(reference, draft_fields) for reference in track.get("pull_requests", [])]

    return any(details and details.get("state") == "OPEN" and details.get("isDraft") and is_green(details) and updated_before(details.get("updatedAt", ""), cutoff) for details in viewed)


def stuck_since(track: dict[str, Any]) -> datetime.datetime:
    result = track.get("result") or {}

    if result.get("outcome") == "blocked" and result.get("at"):
        return datetime.datetime.strptime(result["at"], "%Y-%m-%dT%H:%M:%S%z")

    return updated_at(track)


def section_of(track: dict[str, Any], state_name: str, stale_before: datetime.datetime, stale_hours: float) -> tuple[str, str]:
    outcome = (track.get("result") or {}).get("outcome", "")
    hours = "{:g}".format(stale_hours) + "h"

    if outcome == "failed":
        return "Stale", "the session could not fix it"

    if waiting_draft(track):
        return "Stale", "a green Draft with no decision for over a day"

    if outcome == "done":
        return "Done", ""

    if outcome == "blocked" or state_name in NEEDS_USER_STATES:
        return ("Stale", "stuck for over " + hours) if stuck_since(track) < stale_before else ("Waiting on you", "")

    return ("Stale", "no update for over " + hours) if updated_at(track) < stale_before else ("In flight", "")


def item_text(area: str, track: dict[str, Any], state_name: str, reason: str) -> str:
    result_line = (track.get("result") or {}).get("line", "")
    parts = [area, track["id"], track.get("title", ""), ", ".join(track.get("pull_requests", [])), track.get("note", ""), state_name, result_line, "stale: " + reason if reason else ""]

    return board.SEPARATOR.join(part for part in parts if part)


def track_states(tabs: list[tuple[dict[str, Any], str]]) -> dict[str, str]:
    by_track: dict[str, list[str]] = {}

    for window, tab_state in tabs:
        by_track.setdefault(window.get("track", ""), []).append(tab_state)

    return {track_id: sessions.most_urgent(states) for track_id, states in by_track.items() if track_id}


def recent(items: list[dict[str, Any]], since: float) -> list[dict[str, Any]]:
    return [item for item in items if isinstance(item, dict) and item.get("at", 0) >= since]


def logged_sections(since: float) -> dict[str, list[str]]:
    source_section_prefix = "From "
    shipped = recent(state.JsonStore(board.STATE_NAME, cleanup.FINISHED_NAME).load().get("items", []), since)
    moves = recent(trust.ledger_store().load().get("moves", []), since)
    arrivals = recent(state.JsonStore(board.STATE_NAME, intake.ARRIVALS_NAME, intake.intake_directory()).load().get("items", []), since)
    configured, _ = intake.sources()
    command_sources = [arguments[0] for kind, arguments in configured if kind == intake.COMMAND_KIND]
    sections = {
        "Shipped": [board.SEPARATOR.join(part for part in (item.get("area", ""), item.get("id", ""), item.get("title", ""), ", ".join(item.get("pull_requests", []))) if part) for item in shipped],
        "Level changes": [move["category"] + " L" + str(move["from"]) + " -> L" + str(move["to"]) + ": " + move.get("reason", "") for move in moves],
    }

    sections.update({source_section_prefix + name: [item.get("line", "") for item in arrivals if item.get("source") == name] for name in command_sources})

    return sections


def sorted_items(stale_hours: float) -> dict[str, list[str]]:
    section_names = ("Waiting on you", "Stale", "In flight", "Done", "Shipped", "Level changes")
    stale_before = datetime.datetime.now().astimezone() - datetime.timedelta(hours=stale_hours)
    sections: dict[str, list[str]] = {name: [] for name in section_names}

    for stored in board.load_all():
        area = stored.get("area", "")
        tabs = tab_states(stored)
        states = track_states(tabs)
        track_ids = {track["id"] for track in stored.get("tracks", [])}

        for track in stored.get("tracks", []):
            tab_state = states.get(track["id"], "")
            section, reason = section_of(track, tab_state, stale_before, stale_hours)
            sections[section].append(item_text(area, track, tab_state, reason))

        for window, tab_state in tabs:
            if window.get("track") not in track_ids and not (window.get("adopted") and tab_state == sessions.CLOSED):
                section = "Waiting on you" if tab_state in NEEDS_USER_STATES else "In flight"
                sections[section].append(sessions.window_line(area, window, tab_state))

    return sections


def page(sections: dict[str, list[str]], made_at: datetime.datetime) -> str:
    page_style = "body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}li{margin:.3rem 0}"
    parts = ["<!DOCTYPE html><meta charset=utf-8><title>Brief " + made_at.strftime("%Y-%m-%d") + "</title><style>" + page_style + "</style>"]
    parts.append("<h1>Brief, " + made_at.strftime("%A %d %B %H:%M") + "</h1>")

    for name, items in sections.items():
        parts.append("<h2>" + name + " (" + str(len(items)) + ")</h2><ul>" + "".join("<li>" + html.escape(item) + "</li>" for item in items) + "</ul>")

    return "".join(parts) + "\n"


def summary(sections: dict[str, list[str]]) -> str:
    return ", ".join(str(len(items)) + " " + name.lower() for name, items in sections.items())


def briefs_directory() -> pathlib.Path:
    return locations.state_directory(board.STATE_NAME) / "briefs"


def written_on(day: datetime.datetime) -> list[pathlib.Path]:
    return sorted(briefs_directory().glob("brief-" + day.strftime("%Y-%m-%d") + "-*.html"))


def main(arguments: list[str]) -> int:
    default_stale_hours = 4.0
    already_briefed_status = 3
    options = argparse.ArgumentParser(description="Write the brief page from every board and print its path and a one-line summary.")
    options.add_argument("--stale-hours", type=float, default=default_stale_hours, help="hours without an update before a track counts as stale")
    options.add_argument("--once-a-day", action="store_true", help="print today's brief and exit 3 if one was already written today")
    chosen = options.parse_args(arguments)
    made_at = datetime.datetime.now().astimezone()
    briefs = briefs_directory()
    written_today = written_on(made_at)

    if chosen.once_a_day and written_today:
        print(written_today[-1])
        return already_briefed_status

    earlier = sorted(briefs.glob("brief-*.html"))
    since = earlier[-1].stat().st_mtime if earlier else made_at.timestamp() - DAY_SECONDS
    sections = {**sorted_items(chosen.stale_hours), **logged_sections(since)}
    path = briefs / ("brief-" + made_at.strftime("%Y-%m-%d-%H%M") + ".html")
    contents = page(sections, made_at)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")
    print(path)
    print(summary(sections))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
