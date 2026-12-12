#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime
import importlib
import os
import pathlib
import shutil
import subprocess
import sys
from typing import Any

SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
brief_page = importlib.import_module("brief_page")
sessions = importlib.import_module("sessions")
cleanup = importlib.import_module("cleanup")
intake = importlib.import_module("intake")
state = importlib.import_module("agent_hooks.state")
locations = importlib.import_module("agent_hooks.locations")

STOPPED = {"blocked": "{whose} is waiting for an answer", "error": "{whose} stopped on an error"}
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
    result = board.latest_report(track)

    if result.get("outcome") == "blocked" and result.get("at"):
        return datetime.datetime.strptime(result["at"], "%Y-%m-%dT%H:%M:%S%z")

    return updated_at(track)


def waiting_item(track: dict[str, Any], state_name: str, stale_hours: float) -> tuple[str, str] | None:
    said = board.progress(track)
    result = board.latest_report(track)
    outcome, line = result.get("outcome", ""), board.cut(result.get("line", ""), board.PROGRESS_LIMITS["needs"])
    title = track.get("title") or track["id"]

    if said["needs"]:
        return said["needs"], said["done"] or title

    if outcome == "failed":
        return title, "Its session could not fix it: " + line

    if outcome == "blocked":
        is_stuck = stuck_since(track) < hours_ago(stale_hours)
        return line or title, title + (", stuck for over " + hours_text(stale_hours) if is_stuck else "")

    if waiting_draft(track):
        return "Mark ready: " + title, "Finished and green for over a day"

    return (title, STOPPED[state_name].format(whose="Its session")) if state_name in STOPPED else None


def hours_ago(hours: float) -> datetime.datetime:
    return datetime.datetime.now().astimezone() - datetime.timedelta(hours=hours)


def hours_text(hours: float) -> str:
    return "{:g}".format(hours) + "h"


def track_item(area: str, track: dict[str, Any], state_name: str, stale_hours: float) -> tuple[str, brief_page.Item]:
    waiting = waiting_item(track, state_name, stale_hours)
    pull_requests = tuple(track.get("pull_requests", []))

    if waiting:
        return brief_page.NEEDS_USER, brief_page.Item(*waiting, area, pull_requests)

    is_finished = board.latest_report(track).get("outcome") == "done"
    is_closed = state_name == sessions.CLOSED
    said = {**board.progress(track), "done": board.done_text(track)}
    current = ("done",) if is_finished else ("done", "next") if is_closed else ("done", "now", "next")
    steps = tuple((name, said[name]) for name in current)
    quiet = "No update for over " + hours_text(stale_hours) if updated_at(track) < hours_ago(stale_hours) else ""
    about = "" if is_finished else "Its tab closed" if is_closed else quiet

    return brief_page.IN_PROGRESS, brief_page.Item(track.get("title") or track["id"], about, area, pull_requests, steps)


def tab_item(area: str, window: dict[str, Any], state_name: str) -> tuple[str, brief_page.Item] | None:
    is_users = bool(window.get("adopted"))
    label = window.get("label", "")

    if state_name in STOPPED:
        return brief_page.NEEDS_USER, brief_page.Item(label, STOPPED[state_name].format(whose="Your tab" if is_users else "Its session"), area)

    return None if is_users or state_name == sessions.CLOSED else (brief_page.IN_PROGRESS, brief_page.Item(label, area=area))


def merged_items(finished: list[dict[str, Any]]) -> list[brief_page.Item]:
    merged_suffix = " merged"
    merged = [(item, tuple(pull.removesuffix(merged_suffix) for pull in item.get("pull_requests", []) if pull.endswith(merged_suffix))) for item in finished]

    return [brief_page.Item(item.get("title") or item.get("id", ""), item.get("done", ""), item.get("area", ""), pulls) for item, pulls in merged if pulls]


def arrival_item(source: str, line: str) -> brief_page.Item:
    name, *details = line.removeprefix(source + board.SEPARATOR).split(board.SEPARATOR)

    return brief_page.Item(name, " · ".join(details))


def track_states(tabs: list[tuple[dict[str, Any], str]]) -> dict[str, str]:
    by_track: dict[str, list[str]] = {}

    for window, tab_state in tabs:
        by_track.setdefault(window.get("track", ""), []).append(tab_state)

    return {track_id: sessions.most_urgent(states) for track_id, states in by_track.items() if track_id}


def recent(items: list[dict[str, Any]], since: float) -> list[dict[str, Any]]:
    return [item for item in items if isinstance(item, dict) and item.get("at", 0) >= since]


def logged_sections(since: float) -> dict[str, list[brief_page.Item]]:
    finished = recent(state.JsonStore(board.STATE_NAME, cleanup.FINISHED_NAME).load().get("items", []), since)
    arrivals = recent(state.JsonStore(board.STATE_NAME, intake.ARRIVALS_NAME, intake.intake_directory()).load().get("items", []), since)
    configured, _ = intake.sources()
    command_sources = [arguments[0] for kind, arguments in configured if kind == intake.COMMAND_KIND]
    arrived = {"From " + name: [arrival_item(name, item.get("line", "")) for item in arrivals if item.get("source") == name] for name in command_sources}

    return {brief_page.MERGED: merged_items(finished), **arrived}


def board_sections(stale_hours: float) -> dict[str, list[brief_page.Item]]:
    sections: dict[str, list[brief_page.Item]] = {brief_page.NEEDS_USER: [], brief_page.IN_PROGRESS: []}

    for stored in board.load_all():
        area = stored.get("area", "")
        tabs = tab_states(stored)
        states = track_states(tabs)
        tracks = stored.get("tracks", [])
        track_ids = {track["id"] for track in tracks}
        found = [track_item(area, track, states.get(track["id"], ""), stale_hours) for track in tracks]
        found += [tab_item(area, window, tab_state) for window, tab_state in tabs if window.get("track") not in track_ids]

        for name, item in filter(None, found):
            sections[name].append(item)

    return sections


def summary(sections: dict[str, list[brief_page.Item]]) -> str:
    plural_names = {brief_page.NEEDS_USER: "need you"}
    counts = [(len(items), plural_names.get(name, name) if len(items) > 1 else name) for name, items in sections.items() if items]

    return ", ".join(str(count) + " " + name[:1].lower() + name[1:] for count, name in counts) or "all clear"


def briefs_directory() -> pathlib.Path:
    return locations.state_directory(board.STATE_NAME) / "briefs"


def written_on(day: datetime.datetime) -> list[pathlib.Path]:
    return sorted(briefs_directory().glob("brief-" + day.strftime("%Y-%m-%d") + "-*.html"))


def opened(command: list[str]) -> bool:
    open_timeout_seconds = 20

    if not shutil.which(command[0]):
        return False

    try:
        return subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=open_timeout_seconds, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def open_in_browser(path: pathlib.Path) -> bool:
    system_opener = "open" if sys.platform == "darwin" else "xdg-open"
    is_open_elsewhere = bool(os.environ.get("REX_BLOCK")) and opened(["rex", "open", str(path)])

    return is_open_elsewhere or opened([system_opener, str(path)])


def main(arguments: list[str]) -> int:
    default_stale_hours = 4.0
    already_briefed_status = 3
    options = argparse.ArgumentParser(description="Write the brief page from every board, open it in the browser, and print a one-line summary.")
    options.add_argument("--stale-hours", type=float, default=default_stale_hours, help="hours without an update before a track counts as stale")
    options.add_argument("--once-a-day", action="store_true", help="write nothing and exit 3 if one was already written today")
    chosen = options.parse_args(arguments)
    made_at = datetime.datetime.now().astimezone()
    briefs = briefs_directory()
    written_today = written_on(made_at)

    if chosen.once_a_day and written_today:
        print("today's brief was already written")
        return already_briefed_status

    earlier = sorted(briefs.glob("brief-*.html"))
    since = earlier[-1].stat().st_mtime if earlier else made_at.timestamp() - DAY_SECONDS
    sections = {**board_sections(chosen.stale_hours), **logged_sections(since)}
    path = briefs / ("brief-" + made_at.strftime("%Y-%m-%d-%H%M") + ".html")
    contents = brief_page.page(sections, made_at)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")
    print(summary(sections))

    if open_in_browser(path):
        print("opened in the browser")
    else:
        print("brief: could not open the page in a browser; give the user its path: " + str(path), file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
