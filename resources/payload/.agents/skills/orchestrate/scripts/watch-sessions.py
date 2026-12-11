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

TIMED_OUT_STATUS = 3


def reported_at(window: dict[str, Any], open_blocks: dict[str, list[str]] | None, state: str) -> str:
    answers = [sessions.status_answer(window["session_id"], block) for block in (open_blocks or {}).get(window["window_id"], [])]

    return sessions.latest_at(answers, state)


def where_now(windows: list[dict[str, Any]], live: dict[str, tuple[str, str, dict[str, Any]]] | None) -> list[dict[str, Any]]:
    return [{**window, "session_id": live[window["window_id"]][0]} if live and window["window_id"] in live else window for window in windows]


def tab_states() -> dict[str, dict[str, tuple[str, str]]]:
    states: dict[str, dict[str, tuple[str, str]]] = {}
    live = sessions.live_tabs()

    for stored in board.load_all():
        windows = where_now(stored.get("windows", []), live)
        blocks_by_session = {session: sessions.open_windows(session) for session in {window["session_id"] for window in windows}}
        tab_states_by_window = {window["window_id"]: sessions.tab_state(sessions.pane_states(window, blocks_by_session[window["session_id"]])) for window in windows}
        states[stored.get("area", "")] = {
            window["window_id"]: (tab_states_by_window[window["window_id"]], reported_at(window, blocks_by_session[window["session_id"]], tab_states_by_window[window["window_id"]]))
            for window in windows
        }

    return states


def attention_state(state: str) -> str:
    quiet_states = frozenset({"working", sessions.RUNNING, sessions.UNKNOWN})

    return "" if state in quiet_states else state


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
    waking_events = frozenset({"program_status_changed", "program_status_removed", "child_exited", "process_changed"})
    waking_session_events = frozenset({"window_closed", "block_closed", "window_created", "session_created"})

    try:
        parsed = json.loads(line)
        event = parsed.get("payload", {}).get("event") or parsed
    except (json.JSONDecodeError, AttributeError):
        return False

    if event.get("type") == "block_event":
        return (event.get("payload") or {}).get("name") in waking_events

    return event.get("type") in waking_session_events


def event_streams(session_ids: set[str], selector: selectors.BaseSelector) -> list[subprocess.Popen[bytes]]:
    streams = []

    for scope in [[], *(["-s", session] for session in sorted(session_ids))]:
        stream = subprocess.Popen(["rex", "events", *scope, "--json"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        selector.register(stream.stdout, selectors.EVENT_READ, data=bytearray())
        streams.append(stream)

    return streams


def complete_lines(key: selectors.SelectorKey, selector: selectors.BaseSelector) -> list[str]:
    read_bytes = 65536
    chunk = os.read(key.fd, read_bytes)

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
    new_tab = "new tab"
    adopted = sessions.adopt_open_tabs()
    print(*(sessions.window_line(area, window, new_tab) for area, window in adopted), sep="\n", end="\n" if adopted else "", flush=True)

    return bool(adopted)


def watch(timeout_seconds: float) -> int:
    reconcile_seconds = 60.0
    recheck_seconds = 2.0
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
            next_reconcile = time.monotonic() + reconcile_seconds if due else next_reconcile
            lines = take_changes(tab_states() if due else None)

            if lines or (due and reported_new_tabs()):
                return 0

            next_reconcile = time.monotonic() if woken(selector, min(recheck_seconds, max(deadline - time.monotonic(), 0))) else next_reconcile
    finally:
        for stream in streams:
            stream.kill()
            stream.wait()

    print("no change within " + str(int(timeout_seconds)) + "s")

    return TIMED_OUT_STATUS


def main(arguments: list[str]) -> int:
    default_timeout_seconds = 1800
    options = argparse.ArgumentParser(description="Wait until a repository tab needs the orchestrator or a session reports its result.")
    options.add_argument("--timeout", type=float, default=default_timeout_seconds, help="seconds to wait before exiting with status 3")
    chosen = options.parse_args(arguments)

    return watch(chosen.timeout)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
