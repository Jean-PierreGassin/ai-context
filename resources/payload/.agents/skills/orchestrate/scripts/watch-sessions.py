#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import json
import os
import pathlib
import selectors
import signal
import subprocess
import sys
import time
from typing import Any

SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
sessions = importlib.import_module("sessions")

QUIET_STATES = frozenset({"working", sessions.RUNNING, sessions.UNKNOWN})
WAKING_EVENTS = frozenset({"program_status_changed", "program_status_removed", "child_exited", "process_changed"})
WAKING_SESSION_EVENTS = frozenset({"window_closed", "block_closed", "window_created", "session_created"})
NEW_TAB = "new tab"
TIMED_OUT_STATUS = 3
DEFAULT_TIMEOUT_SECONDS = 1800
RECHECK_SECONDS = 2.0
RECONCILE_SECONDS = 60.0
READ_BYTES = 65536


def reported_at(window: dict[str, Any], open_blocks: dict[str, list[str]] | None, state: str) -> str:
    answers = [sessions.session_name.rex_json("block", "call", "-s", window["session_id"], "-b", block, "program_status") for block in (open_blocks or {}).get(window["window_id"], [])]
    records = [record for answer in answers for record in answer.get("records") or [] if isinstance(record, dict)]

    return max((str(record.get("updated_at", "")) for record in records if record.get("state") == state), default="")


def tab_states() -> dict[str, dict[str, tuple[str, str]]]:
    states: dict[str, dict[str, tuple[str, str]]] = {}

    for stored in board.load_all():
        windows = stored.get("windows", [])
        blocks_by_session = {session: sessions.open_windows(session) for session in {window["session_id"] for window in windows}}
        tab_states_by_window = {window["window_id"]: sessions.tab_state(sessions.pane_states(window, blocks_by_session[window["session_id"]])) for window in windows}
        states[stored.get("area", "")] = {
            window["window_id"]: (tab_states_by_window[window["window_id"]], reported_at(window, blocks_by_session[window["session_id"]], tab_states_by_window[window["window_id"]]))
            for window in windows
        }

    return states


def attention_state(state: str) -> str:
    return "" if state in QUIET_STATES else state


def take_tabs_and_results(stored: dict[str, Any], states: dict[str, tuple[str, str]]) -> list[str]:
    area = stored.get("area", "")
    lines = []

    for window in stored.get("windows", []):
        state, stamp = states.get(window["window_id"], (sessions.UNKNOWN, ""))
        seen = (attention_state(state), stamp if attention_state(state) else "")

        if state == sessions.UNKNOWN or (window.get("seen_state", ""), window.get("seen_at", "")) == seen:
            continue

        window["seen_state"], window["seen_at"] = seen
        lines += [sessions.window_line(area, window, state)] if window["seen_state"] else []

    for track in stored.get("tracks", []):
        result = track.get("result") or {}

        if result and not result.get("seen"):
            result["seen"] = True
            lines.append(board.SEPARATOR.join([area, track["id"], board.result_text(result)]))

    return lines


def print_changes(stored: dict[str, Any], states: dict[str, tuple[str, str]]) -> list[str]:
    lines = take_tabs_and_results(stored, states)
    print(*lines, sep="\n", end="\n" if lines else "", flush=True)

    return lines


def take_changes(states: dict[str, dict[str, tuple[str, str]]] | None) -> list[str]:
    areas = [stored.get("area", "") for stored in board.load_all()]

    return [line for area in areas for line in board.store(area).update(lambda stored, chosen=area: print_changes(stored, (states or {}).get(chosen, {})))]


def wakes(line: str) -> bool:
    try:
        parsed = json.loads(line)
        event = parsed.get("payload", {}).get("event") or parsed
    except (json.JSONDecodeError, AttributeError):
        return False

    if event.get("type") == "block_event":
        return (event.get("payload") or {}).get("name") in WAKING_EVENTS

    return event.get("type") in WAKING_SESSION_EVENTS


def event_streams(session_ids: set[str], selector: selectors.BaseSelector) -> list[subprocess.Popen[bytes]]:
    streams = []

    for scope in [[], *(["-s", session] for session in sorted(session_ids))]:
        stream = subprocess.Popen(["rex", "events", *scope, "--json"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        selector.register(stream.stdout, selectors.EVENT_READ, data=bytearray())
        streams.append(stream)

    return streams


def complete_lines(key: selectors.SelectorKey, selector: selectors.BaseSelector) -> list[str]:
    chunk = os.read(key.fd, READ_BYTES)

    if not chunk:
        selector.unregister(key.fileobj)
        return []

    pending = key.data
    pending.extend(chunk)
    *lines, rest = pending.split(b"\n")
    pending[:] = rest

    return [line.decode("utf-8", "replace") for line in lines]


def woken(selector: selectors.BaseSelector, wait_seconds: float) -> bool:
    if not selector.get_map():
        time.sleep(wait_seconds)
        return False

    ready = selector.select(timeout=wait_seconds)

    return any(wakes(line) for key, _ in ready for line in complete_lines(key, selector))


def reported_new_tabs() -> bool:
    adopted = sessions.adopt_open_tabs()
    print(*(sessions.window_line(area, window, NEW_TAB) for area, window in adopted), sep="\n", end="\n" if adopted else "", flush=True)

    return bool(adopted)


def watch(timeout_seconds: float) -> int:
    selector = selectors.DefaultSelector()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(TIMED_OUT_STATUS))

    if reported_new_tabs():
        return 0

    windows = [window for stored in board.load_all() for window in stored.get("windows", [])]
    streams = event_streams({window["session_id"] for window in windows}, selector)
    deadline = time.monotonic() + timeout_seconds
    next_reconcile = time.monotonic()

    try:
        while time.monotonic() < deadline:
            due = time.monotonic() >= next_reconcile
            next_reconcile = time.monotonic() + RECONCILE_SECONDS if due else next_reconcile
            lines = take_changes(tab_states() if due else None)

            if lines or (due and reported_new_tabs()):
                return 0

            next_reconcile = time.monotonic() if woken(selector, min(RECHECK_SECONDS, max(deadline - time.monotonic(), 0))) else next_reconcile
    finally:
        for stream in streams:
            stream.kill()
            stream.wait()

    print("no change within " + str(int(timeout_seconds)) + "s")

    return TIMED_OUT_STATUS


def main(arguments: list[str]) -> int:
    options = argparse.ArgumentParser(description="Wait until a repository tab needs the orchestrator or a session reports its result.")
    options.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="seconds to wait before exiting with status 3")
    chosen = options.parse_args(arguments)

    return watch(chosen.timeout)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
