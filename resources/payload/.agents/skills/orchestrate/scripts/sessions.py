#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import importlib
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any

INSTALL_ROOT_DEPTH = 4
SKILLS_DEPTH = 2
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
checkouts = importlib.import_module("checkouts")
session_name = importlib.import_module("agent_hooks.session_name")

AGENT_TAB = SCRIPT_PATH.parents[SKILLS_DEPTH] / "dispatch-session" / "scripts" / "agent-tab.py"
USAGE = (
    "usage: sessions.py open <folder> <label> [--track <id>] -- <command> [<argument>...]\n"
    "       sessions.py status [<area>]\n"
    "       sessions.py retire <area>\n"
    "       sessions.py close <area> <label>\n"
    "       sessions.py reopen <area> <label> -- <command> [<argument>...]"
)
USAGE_STATUS = 2
REPORTED_STATES = ("blocked", "error", "working", "idle", "done")
UNLISTED_STATE = "idle"
NO_AGENT = "no agent"
RUNNING = "running"
CLOSED = "closed"
UNKNOWN = "unknown"
STATES_BY_URGENCY = ("blocked", "error", UNKNOWN, "working", RUNNING, "idle", "done", NO_AGENT, CLOSED)
SHELLS = frozenset({"bash", "dash", "fish", "ksh", "sh", "tcsh", "zsh"})
RETIRED = "retired"
TRUST_WAIT_SECONDS = 30.0


def window_blocks(window: dict[str, Any]) -> list[str]:
    return [str(block.get("block_id")) for layer in window.get("layers") or [] for block in layer.get("blocks") or []]


def open_windows(session: str) -> dict[str, list[str]] | None:
    listing = session_name.rex_json("window", "ls", "-s", session, "--json")

    if "windows" in listing:
        return {str(window.get("window_id")): window_blocks(window) for window in listing["windows"] or [] if isinstance(window, dict)}

    sessions = session_name.rex_json("session", "list", "--json").get("sessions")
    live_sessions = {str(listed.get("session_id")) for listed in sessions or [] if isinstance(listed, dict)}

    return {} if sessions is not None and session not in live_sessions else None


def unreported_state(session: str, block: str) -> str:
    answer = session_name.rex_json("block", "call", "-s", session, "-b", block, "process")

    if not answer:
        return UNKNOWN

    foreground = answer.get("foreground") or {}

    if not foreground:
        return NO_AGENT if answer.get("last_exit") is not None else UNKNOWN

    return NO_AGENT if foreground.get("name") in SHELLS else RUNNING


def status_answer(session: str, block: str) -> dict[str, Any]:
    return session_name.rex_json("block", "call", "-s", session, "-b", block, "program_status")


def latest_at(answers: list[dict[str, Any]], state: str = "") -> str:
    records = [record for answer in answers for record in answer.get("records") or [] if isinstance(record, dict)]

    return max((str(record.get("updated_at") or "") for record in records if not state or record.get("state") == state), default="")


def block_state(session: str, block: str) -> str:
    return answered_state(session, block, status_answer(session, block))


def answered_state(session: str, block: str, answer: dict[str, Any]) -> str:
    if "records" not in answer:
        return UNKNOWN

    reported = {record.get("state") for record in answer["records"] or [] if isinstance(record, dict)}

    if not reported:
        return unreported_state(session, block)

    known = {state if state in REPORTED_STATES else UNLISTED_STATE for state in reported}

    return next(state for state in STATES_BY_URGENCY if state in known)


def pane_states(window: dict[str, Any], open_blocks: dict[str, list[str]] | None) -> list[str]:
    if open_blocks is None:
        return [UNKNOWN]

    if window["window_id"] not in open_blocks:
        return [CLOSED]

    return [block_state(window["session_id"], block) for block in open_blocks[window["window_id"]]]


def most_urgent(states: list[str]) -> str:
    return next((state for state in STATES_BY_URGENCY if state in states), NO_AGENT)


def tab_state(states: list[str]) -> str:
    reported = [state for state in states if state in REPORTED_STATES]

    return most_urgent(reported or states)


def record_window(stored: dict[str, Any], area: str, window: dict[str, Any]) -> None:
    stored.setdefault("area", area)
    stored["windows"] = [*(recorded for recorded in stored.get("windows", []) if recorded["window_id"] != window["window_id"]), window]


def trust_prompt(session: str, block: str) -> tuple[str, int] | None:
    heading = "Accessing workspace:"
    accepting = ("Yes, I trust this folder", "Yes, I trust this folder and its repository")
    prompt_mark = "❯"
    captured = session_name.run_rex("capture", "-s", session, "-b", block)
    lines = [line.strip() for line in captured.stdout.splitlines()] if captured is not None and captured.returncode == 0 else []
    shown = {line.removeprefix(prompt_mark).strip(): index for index, line in enumerate(lines)}
    yes_row = next((shown[choice] for choice in accepting if choice in shown), None)
    no_row = shown.get("No, exit")
    cursor = next((row for row in (no_row, yes_row) if row is not None and lines[row].startswith(prompt_mark)), None)

    if heading not in lines or yes_row is None or no_row is None or cursor is None:
        return None

    after_heading = lines[lines.index(heading) + 1 :]
    path_start = next((index for index, line in enumerate(after_heading) if line), len(after_heading))
    path_end = next((index for index, line in enumerate(after_heading) if index > path_start and not line), len(after_heading))

    return "".join(after_heading[path_start:path_end]), yes_row - cursor


def still_starting(session: str, block: str) -> bool:
    answer = status_answer(session, block)

    return "records" in answer and all(isinstance(record, dict) and record.get("state") == "blocked" for record in answer["records"] or [])


def accept_trust_prompt(session: str, window_id: str, folder: str, wait_seconds: float) -> None:
    poll_seconds = 0.3
    deadline = time.monotonic() + wait_seconds
    block = next(iter((open_windows(session) or {}).get(window_id, [])), "")
    moved = False

    while block and time.monotonic() < deadline:
        prompt = trust_prompt(session, block)

        if prompt is not None and prompt[0] != folder:
            return

        if prompt == (folder, 0):
            session_name.run_rex("send-key", "-s", session, "-b", block, "enter")
            return

        if prompt is None and not still_starting(session, block):
            return

        if prompt is not None and not moved:
            moved = True
            key = "down" if prompt[1] > 0 else "up"

            for _ in range(abs(prompt[1])):
                session_name.run_rex("send-key", "-s", session, "-b", block, key)

        time.sleep(poll_seconds)


def open_window(folder: str, label: str, track: str, command: list[str], trust_wait_seconds: float = TRUST_WAIT_SECONDS) -> int:
    opened = subprocess.run(
        [sys.executable, str(AGENT_TAB), folder, label, "--", *command],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )

    if opened.returncode != 0:
        sys.stderr.write(opened.stderr)
        return opened.returncode

    session, window_id = opened.stdout.split()
    area = session_name.area_for(folder) or label
    window = {"session_id": session, "window_id": window_id, "label": label, "folder": folder, "track": track}
    board.store(area).update(lambda stored: record_window(stored, area, window))
    print(area, session, window_id, flush=True)
    accept_trust_prompt(session, window_id, folder, trust_wait_seconds)

    return 0


def window_line(area: str, window: dict[str, Any], state: str) -> str:
    parts = [area, window.get("label", ""), state, board.tab_owner(window)]

    return board.SEPARATOR.join(part for part in parts if part)


def windows_with_panes(windows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], list[str]]]:
    blocks_by_session = {session: open_windows(session) for session in {window["session_id"] for window in windows}}

    return [(window, pane_states(window, blocks_by_session[window["session_id"]])) for window in windows]


def busy_state(panes: list[str]) -> str:
    retirable_states = frozenset({"idle", "done", NO_AGENT, CLOSED})
    busy = [state for state in panes if state not in retirable_states]

    return most_urgent(busy) if busy else ""


def own_window_id() -> str:
    return str(session_name.rex_json("whoami", "--json").get("window_id") or "")


def agent_folder(session: str, blocks: list[str]) -> str:
    for block in blocks:
        answer = session_name.rex_json("block", "call", "-s", session, "-b", block, "process")
        folder = ((answer.get("foreground") or {}).get("cwd") or (answer.get("child") or {}).get("cwd") or "") if answer else ""

        if folder:
            return str(folder)

    return ""


def transcript_folder(record: dict[str, Any]) -> str | None:
    command = [str(word) for word in record.get("command") or []]

    if record.get("program") != "claude" or "--resume" not in command[:-1]:
        return ""

    session_id = command[command.index("--resume") + 1]
    transcript = next(iter(sorted(session_name.claude_config().glob("projects/*/" + glob.escape(session_id) + ".jsonl"))), None)

    tail_bytes = 4_194_304

    try:
        with transcript.open("rb") if transcript else open(os.devnull, "rb") as reading:
            reading.seek(max(0, reading.seek(0, os.SEEK_END) - tail_bytes))
            lines = reading.read().decode(errors="replace").splitlines()
    except OSError:
        return None

    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue

        if isinstance(entry, dict) and entry.get("cwd"):
            return str(entry["cwd"])

    return None


def pane_folders(session: str, block: str) -> list[str] | None:
    answer = session_name.rex_json("block", "call", "-s", session, "-b", block, "process")
    resumable = session_name.rex_json("block", "call", "-s", session, "-b", block, "program_resume_records")

    if not answer or "records" not in resumable:
        return None

    process_folders = [str(process["cwd"]) for process in (answer.get("foreground") or {}, answer.get("child") or {}) if process.get("cwd")]
    agent_folders = [transcript_folder(record) for record in resumable["records"] or [] if isinstance(record, dict)]

    if None in agent_folders or (not process_folders and answer.get("last_exit") is None):
        return None

    return [folder for folder in [*process_folders, *agent_folders] if folder]


def live_pane_folders() -> list[tuple[str, list[str] | None]] | None:
    live = live_tabs()

    if live is None:
        return None

    return [(str(listed.get("label") or window_id), pane_folders(session, block)) for window_id, (session, _, listed) in live.items() for block in window_blocks(listed)]


def live_tabs() -> dict[str, tuple[str, str, dict[str, Any]]] | None:
    listed = session_name.rex_json("session", "list", "--json").get("sessions")

    if listed is None:
        return None

    live: dict[str, tuple[str, str, dict[str, Any]]] = {}

    for listed_session in listed:
        session = str(listed_session.get("session_id"))
        listing = session_name.rex_json("window", "ls", "-s", session, "--json")

        if "windows" not in listing:
            return None

        live.update({str(window.get("window_id")): (session, str(listed_session.get("label") or ""), window) for window in listing["windows"] or [] if isinstance(window, dict)})

    return live


def tab_area(session_label: str, folder: str) -> str:
    area = session_label or session_name.area_for(folder)

    return area if board.area_slug(area) else ""


def follow_live_tabs(stored: dict[str, Any], live: dict[str, tuple[str, str, dict[str, Any]]]) -> list[dict[str, Any]]:
    kept, moved = [], []

    for window in stored.get("windows", []):
        session, session_label, listed = live.get(window["window_id"], ("", "", {}))
        window.update({"session_id": session, "label": str(listed.get("label") or window["label"])} if session else {})
        elsewhere = board.area_slug(tab_area(session_label, window["folder"])) != board.area_slug(stored.get("area", ""))

        if window.get("adopted") and (not session or elsewhere):
            moved += [window] if session else []
            continue

        kept.append(window)

    stored["windows"] = kept

    return moved


def adopt(stored: dict[str, Any], area: str, window: dict[str, Any]) -> bool:
    if any(recorded["window_id"] == window["window_id"] for recorded in stored.get("windows", [])):
        return False

    record_window(stored, area, window)

    return True


def new_tab(window_id: str, live_tab: tuple[str, str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    session, session_label, listed = live_tab
    folder = agent_folder(session, window_blocks(listed))
    tab = {"session_id": session, "window_id": window_id, "label": str(listed.get("label") or ""), "folder": folder, "track": "", "adopted": True}

    return tab_area(session_label, folder), tab


def adopt_open_tabs() -> list[tuple[str, dict[str, Any]]]:
    live = live_tabs()

    if live is None:
        return []

    moved = [window for stored in board.load_all() for window in board.store(stored.get("area", "")).update(lambda current: follow_live_tabs(current, live))]
    recorded = {window["window_id"] for stored in board.load_all() for window in stored.get("windows", [])} | {own_window_id()}
    found = [new_tab(window_id, live_tab) for window_id, live_tab in live.items() if window_id not in recorded and window_id not in {window["window_id"] for window in moved}]

    for window in moved:
        area = tab_area(live[window["window_id"]][1], window["folder"])
        board.store(area).update(lambda stored, chosen=area, tab=window: adopt(stored, chosen, tab)) if area else None

    return [(area, tab) for area, tab in found if area and board.store(area).update(lambda stored, chosen=area, tab=tab: adopt(stored, chosen, tab))]


def status(area: str) -> int:
    adopt_open_tabs()

    for stored in board.load_all(area):
        area_name = stored.get("area", "")

        for window, panes in windows_with_panes(stored.get("windows", [])):
            print(window_line(area_name, window, tab_state(panes)))

        for window in stored.get("retired", []):
            print(window_line(area_name, window, RETIRED))

    return 0


def owned_checkouts(stored: dict[str, Any]) -> list[str]:
    tracked = [path for track in stored.get("tracks", []) for field in board.PATH_FIELDS for path in track.get(field, [])]
    tab_worktrees = [window["folder"] for window in stored.get("windows", []) if checkouts.is_linked_worktree(window["folder"])]

    return list(dict.fromkeys([*tracked, *tab_worktrees]))


def retire_blockers(stored: dict[str, Any], tabs: list[tuple[dict[str, Any], list[str]]]) -> list[str]:
    busy = [window["label"] + ": " + busy_state(panes) for window, panes in tabs if busy_state(panes)]

    return [*busy, *(problem for path in owned_checkouts(stored) for problem in checkouts.local_only_work(path))]


def close_window(window: dict[str, Any]) -> str:
    panes = pane_states(window, open_windows(window["session_id"]))

    if panes == [CLOSED]:
        return ""

    if busy_state(panes):
        return window["label"] + ": " + busy_state(panes)

    closed = session_name.run_rex("window", "close", "-s", window["session_id"], window["window_id"])

    if closed is not None and closed.returncode == 0:
        return ""

    return "" if pane_states(window, open_windows(window["session_id"])) == [CLOSED] else window["label"] + ": rex could not close it"


def move_to_retired(stored: dict[str, Any], window_ids: set[str]) -> None:
    retiring = [window for window in stored.get("windows", []) if window["window_id"] in window_ids]
    stored["windows"] = [window for window in stored.get("windows", []) if window["window_id"] not in window_ids]
    stored.setdefault("retired", []).extend(retiring)


def remove_empty_sessions(sessions: set[str]) -> None:
    for session in sessions:
        if open_windows(session) == {}:
            session_name.run_rex("kill", session)


def report_retired(stored: dict[str, Any], closed_count: int) -> None:
    noun = "tab" if closed_count == 1 else "tabs"
    print("retired " + stored.get("area", "") + ": closed " + str(closed_count) + " " + noun)

    for pull_request in dict.fromkeys(pull for track in stored.get("tracks", []) for pull in track.get("pull_requests", [])):
        print("watch " + pull_request)


def close(area: str, label: str) -> int:
    stored = next(iter(board.load_all(area)), {})
    window = next((window for window in stored.get("windows", []) if window.get("label") == label and not window.get("adopted")), None)

    if window is None:
        print("no tab " + label + " opened from here in " + stored.get("area", area), file=sys.stderr)
        return 1

    if window.get("track"):
        print(label + " is on track " + window["track"] + ", so retire the area instead")
        return 1

    reasons = close_opened(area, window)

    if reasons:
        print(*reasons, sep="\n")
        return 1

    print("closed " + stored.get("area", area) + board.SEPARATOR + label)

    return 0


def close_opened(area: str, window: dict[str, Any], pushed_heads: frozenset[str] = frozenset()) -> list[str]:
    local_work = checkouts.local_only_work(window["folder"], pushed_heads) if checkouts.is_linked_worktree(window["folder"]) else []
    reasons = local_work or [reason for reason in [close_window(window)] if reason]

    if reasons:
        return reasons

    board.store(area).update(lambda current: current.update(windows=[kept for kept in current.get("windows", []) if kept["window_id"] != window["window_id"]]))
    remove_empty_sessions({window["session_id"]})

    return []


def retire(area: str) -> int:
    stored = next(iter(board.load_all(area)), None)

    if stored is None:
        print("no board for " + area, file=sys.stderr)
        return 1

    opened_here = {**stored, "windows": [window for window in stored.get("windows", []) if not window.get("adopted")]}
    tabs = windows_with_panes(opened_here["windows"])
    blockers = retire_blockers(opened_here, tabs)

    if blockers:
        print("\n  ".join([stored.get("area", area) + " stays open:", *blockers]))
        return 1

    reasons = {window["window_id"]: close_window(window) for window, _ in tabs}
    retired_ids = {window_id for window_id, reason in reasons.items() if not reason}
    board.store(area).update(lambda current: move_to_retired(current, retired_ids))
    remove_empty_sessions({window["session_id"] for window, _ in tabs})
    report_retired(stored, sum(1 for window, panes in tabs if panes != [CLOSED] and window["window_id"] in retired_ids))
    kept = [reason for reason in reasons.values() if reason]

    if kept:
        print("\n  ".join([stored.get("area", area) + " kept open:", *kept]))

    return 1 if kept else 0


def take_retired(stored: dict[str, Any], label: str) -> dict[str, Any] | None:
    window = next((window for window in stored.get("retired", []) if window["label"] == label), None)

    if window is not None:
        stored["retired"].remove(window)

    return window


def reopen(area: str, label: str, command: list[str]) -> int:
    window = board.store(area).update(lambda stored: take_retired(stored, label)) if board.load_all(area) else None

    if window is None:
        print("no retired tab " + label + " on the " + area + " board", file=sys.stderr)
        return 1

    opened = open_window(window["folder"], label, window.get("track", ""), command)

    if opened != 0:
        board.store(area).update(lambda stored: stored.setdefault("retired", []).append(window))

    return opened


def parse_open(arguments: list[str]) -> tuple[argparse.Namespace | None, list[str]]:
    if "--" not in arguments:
        return None, []

    separator = arguments.index("--")
    fixed = argparse.ArgumentParser(prog="sessions.py open", add_help=False)
    fixed.add_argument("folder")
    fixed.add_argument("label")
    fixed.add_argument("--track", default="")
    fixed.add_argument("--trust-wait-seconds", type=float, default=TRUST_WAIT_SECONDS, help=argparse.SUPPRESS)
    options, unknown = fixed.parse_known_args(arguments[:separator])

    return (None, []) if unknown else (options, arguments[separator + 1 :])


def open_command(arguments: list[str]) -> int:
    options, command = parse_open(arguments)

    if options is None or not options.label.strip() or not command:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    if not os.path.isdir(options.folder):
        print("not a folder: " + options.folder, file=sys.stderr)
        return USAGE_STATUS

    return open_window(os.path.realpath(options.folder), options.label, options.track, command, options.trust_wait_seconds)


def main(arguments: list[str]) -> int:
    close_argument_count = 2
    reopen_fixed_count = 2
    command, rest = (arguments[0], arguments[1:]) if arguments else ("", [])

    if command == "open":
        return open_command(rest)

    if command == "status" and not rest:
        return status("")

    if command == "status" and len(rest) == 1 and board.area_slug(rest[0]):
        return status(rest[0])

    named_area = bool(rest) and bool(board.area_slug(rest[0]))

    if command == "retire" and named_area and len(rest) == 1:
        return retire(rest[0])

    if command == "close" and named_area and len(rest) == close_argument_count:
        return close(rest[0], rest[1])

    separator = rest.index("--") if "--" in rest else -1

    if command == "reopen" and named_area and separator == reopen_fixed_count and rest[separator + 1 :]:
        return reopen(rest[0], rest[1], rest[separator + 1 :])

    print(USAGE, file=sys.stderr)

    return USAGE_STATUS


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
