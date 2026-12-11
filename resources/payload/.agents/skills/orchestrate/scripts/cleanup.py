#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime
import fnmatch
import glob
import importlib
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time
from typing import Any

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
checkouts = importlib.import_module("checkouts")
locations = importlib.import_module("agent_hooks.locations")
sessions = importlib.import_module("sessions")
state = importlib.import_module("agent_hooks.state")

PULL_REQUEST = re.compile(r"^(?P<repository>[\w.-]+/[\w.-]+)#(?P<number>\d+)$")
FINISHED_STATES = frozenset({"MERGED", "CLOSED"})
FINISHED_NAME = "shipped"
BRANCH_PREFIX = "refs/heads/"
GH_TIMEOUT_SECONDS = 30


def pull_request(reference: str, fields: str = "state,headRefOid") -> dict[str, Any] | None:
    match = PULL_REQUEST.match(reference)

    if match is None:
        return None

    command = ["gh", "pr", "view", match["number"], "-R", match["repository"], "--json", fields]

    try:
        viewed = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=GH_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None

    return json.loads(viewed.stdout) if viewed.returncode == 0 else None


def finished_pull_requests(track: dict[str, Any]) -> tuple[dict[str, dict[str, Any]] | None, list[str]]:
    references = track.get("pull_requests", [])
    viewed = {reference: pull_request(reference) for reference in references}
    unreadable = [reference for reference, details in viewed.items() if details is None]

    if not references or unreadable or any(details["state"] not in FINISHED_STATES for details in viewed.values()):
        return None, ["could not read " + reference for reference in unreadable]

    return viewed, []


def record_finished(area: str, track: dict[str, Any], finished: dict[str, dict[str, Any]]) -> None:
    finished_kept_seconds = datetime.timedelta(days=7).total_seconds()
    kept_after = time.time() - finished_kept_seconds
    entry = {"at": time.time(), "area": area, "id": track["id"], "title": track.get("title", ""), "done": board.progress(track)["done"], "pull_requests": [reference + " " + details["state"].lower() for reference, details in finished.items()]}
    state.JsonStore(board.STATE_NAME, FINISHED_NAME).update(lambda log: log.update(items=[*(item for item in log.get("items", []) if item.get("at", 0) >= kept_after), entry]))


def config_rules(keyword: str) -> list[tuple[str, str]]:
    rule_parts = 3
    rules = [line.split(maxsplit=rule_parts - 1) for line in locations.config_lines(board.STATE_NAME)]

    return [(os.path.expanduser(rule[1]), rule[2]) for rule in rules if len(rule) == rule_parts and rule[0] == keyword]


def lives_in(path: str, pattern: str) -> bool:
    return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, os.path.realpath(pattern))


def siblings(path: str) -> list[str]:
    siblings_keyword = "siblings"
    patterns = [os.path.expanduser(sibling).replace("{name}", glob.escape(os.path.basename(path))) for pattern, sibling in config_rules(siblings_keyword) if lives_in(path, pattern)]

    return [found for pattern in patterns for found in sorted(glob.glob(pattern)) if os.path.realpath(found) != os.path.realpath(path)]


def teardown_command(path: str, branch: str) -> list[str]:
    teardown_keyword = "teardown"
    placeholder = re.compile(r"\{(?:path|name|branch)\}")
    values = {"{path}": shlex.quote(path), "{name}": shlex.quote(os.path.basename(path)), "{branch}": shlex.quote(branch)}
    rule = next((command for pattern, command in config_rules(teardown_keyword) if lives_in(path, pattern)), None)

    return ["sh", "-c", placeholder.sub(lambda found: values[found[0]], rule)] if rule else ["git", "worktree", "remove", path]


def is_within(folder: str, path: str) -> bool:
    return folder == path or folder.startswith(path.rstrip(os.sep) + os.sep)


def works_within(folders: list[str], path: str) -> bool:
    return any(is_within(os.path.realpath(folder), os.path.realpath(path)) for folder in folders)


def open_tabs_within(path: str, panes: list[tuple[str, list[str] | None]] | None) -> list[str]:
    tabs = [window for stored in board.load_all() for window in stored.get("windows", [])]
    recorded = [window["label"] for window in tabs if is_within(window["folder"], path)]
    working = [label for label, folders in panes or [] if folders and works_within(folders, path)]
    unlisted = [path + ": rex could not list the open tabs"] if panes is None else []
    unanswered = [path + ": rex could not tell where tab " + label + " works" for label, folders in panes or [] if folders is None]

    return list(dict.fromkeys([*unlisted, *(path + ": tab " + label + " is still open there" for label in [*recorded, *working]), *unanswered]))


def other_owners(path: str, area: str, track_id: str) -> list[str]:
    owners = [
        stored.get("area", "") + board.SEPARATOR + track["id"]
        for stored in board.load_all()
        for track in stored.get("tracks", [])
        if (stored.get("area", ""), track["id"]) != (area, track_id) and any(is_within(owned, path) for field in board.PATH_FIELDS for owned in track.get(field, []))
    ]

    return [path + ": " + owner + " also records it" for owner in owners]


def path_blockers(path: str, heads: frozenset[str], owner: tuple[str, str], panes: list[tuple[str, list[str] | None]] | None) -> list[str]:
    entry = checkouts.worktree_entry(path)

    if not checkouts.is_linked_worktree(path) or not entry:
        return [path + ": not the root of a linked worktree, so it is left for you"]

    locked = [path + ": locked" + (" (" + entry["locked"] + ")" if entry["locked"] else "")] if "locked" in entry else []

    return [*locked, *open_tabs_within(path, panes), *other_owners(path, *owner), *checkouts.local_only_work(path, heads)]


def located(path: str) -> tuple[str, str, str]:
    branch = checkouts.worktree_entry(path).get("branch", "").removeprefix(BRANCH_PREFIX)

    return path, branch, checkouts.worktrees(path)[0]["worktree"]


def tear_down(path: str, branch: str, main_checkout: str) -> str:
    teardown_timeout_seconds = 600

    if not os.path.exists(path):
        return ""

    try:
        removed = subprocess.run(teardown_command(path, branch), cwd=main_checkout, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=teardown_timeout_seconds, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return path + ": teardown did not finish"

    if os.path.exists(path):
        return path + ": teardown left it in place (" + (removed.stderr.strip().splitlines() or ["exit " + str(removed.returncode)])[-1] + ")"

    return ""


def delete_branch(path: str, branch: str, main_checkout: str) -> str:
    checkouts.run_git(main_checkout, "worktree", "prune")

    if not branch or checkouts.run_git(main_checkout, "rev-parse", "--verify", "--quiet", BRANCH_PREFIX + branch).returncode != 0:
        return ""

    deleted = checkouts.run_git(main_checkout, "branch", "-D", branch)

    return "" if deleted.returncode == 0 else path + ": removed, but branch " + branch + " was kept (" + deleted.stderr.strip() + ")"


def remove(path: str, branch: str, main_checkout: str) -> str:
    return tear_down(path, branch, main_checkout) or delete_branch(path, branch, main_checkout)


def close_track_tabs(area: str, track_id: str, heads: frozenset[str]) -> tuple[int, list[str]]:
    stored = next(iter(board.load_all(area)), {})
    tabs = [window for window in stored.get("windows", []) if window.get("track") == track_id and not window.get("adopted")]
    live = sessions.live_tabs() if tabs else {}

    if live is None:
        return 0, ["rex could not list the open tabs"]

    followed = [{**window, "session_id": live[window["window_id"]][0]} if window["window_id"] in live else window for window in tabs]
    reasons = [sessions.close_opened(area, window, heads) for window in followed]
    closed = sum(1 for window, kept in zip(followed, reasons) if not kept and window["window_id"] in live)

    return closed, [reason for kept in reasons for reason in kept]


def clean_track(area: str, track: dict[str, Any], heads: frozenset[str]) -> tuple[int, list[str], list[str]]:
    recorded = dict.fromkeys(path for field in board.PATH_FIELDS for path in track.get(field, []))
    paths = [path for path in recorded if os.path.exists(path)]
    checked = dict.fromkeys([*paths, *(sibling for path in paths for sibling in siblings(path))])
    local_work = [problem for path in checked for problem in checkouts.local_only_work(path, heads)]
    closed, refused = (0, []) if local_work else close_track_tabs(area, track["id"], heads)
    panes = sessions.live_pane_folders() if checked else []
    blockers = list(dict.fromkeys([*refused, *(problem for path in checked for problem in path_blockers(path, heads, (area, track["id"]), panes))]))

    if blockers:
        return closed, [], blockers

    locations_of_paths = [located(path) for path in paths]
    failures = [failure for failure in (remove(*location) for location in locations_of_paths) if failure]

    return closed, [path for path in paths if not os.path.exists(path)], failures


def cleaned_line(closed: int, removed: list[str]) -> str:
    tabs = "closed " + str(closed) + (" tab, " if closed == 1 else " tabs, ") if closed else ""

    return "cleaned, " + tabs + "removed " + str(len(removed)) + " checkout(s)"


def forget_track(stored: dict[str, Any], track_id: str) -> None:
    board.remove_track(stored, track_id)
    stored["retired"] = [window for window in stored.get("retired", []) if window.get("track") != track_id]


def forget_paths(stored: dict[str, Any], track_id: str, removed: list[str]) -> None:
    track = board.find_track(stored, track_id) or {}

    for field in board.PATH_FIELDS:
        track[field] = [path for path in track.get(field, []) if path not in removed]


def cleanup(area: str) -> int:
    questions = 0

    for stored in board.load_all(area):
        area_name = stored.get("area", "")

        for track in (track for track in stored.get("tracks", []) if not track.get(board.MISTAKE_FIELD)):
            finished, unreadable = finished_pull_requests(track)

            if finished is None:
                questions += len(unreadable)
                print(*(area_name + board.SEPARATOR + track["id"] + board.SEPARATOR + line for line in unreadable), sep="\n", end="\n" if unreadable else "")
                continue

            closed, removed, problems = clean_track(area_name, track, frozenset(details["headRefOid"] for details in finished.values()))

            if problems:
                questions += 1
                board.store(area_name).update(lambda current, track_id=track["id"], gone=removed: forget_paths(current, track_id, gone))
                print("\n  ".join([area_name + board.SEPARATOR + track["id"] + " needs you:", *problems]))
                continue

            board.store(area_name).update(lambda current, track_id=track["id"]: forget_track(current, track_id))
            record_finished(area_name, track, finished)
            print(area_name + board.SEPARATOR + track["id"] + board.SEPARATOR + cleaned_line(closed, removed))

    return 1 if questions else 0


def owned_paths(boards: list[dict[str, Any]]) -> set[str]:
    tracked = {path for stored in boards for track in stored.get("tracks", []) for field in board.PATH_FIELDS for path in track.get(field, [])}
    tabs = {window["folder"] for stored in boards for kind in ("windows", "retired") for window in stored.get(kind, [])}

    return tracked | tabs


def strays() -> int:
    panes = sessions.live_pane_folders()

    if panes is None:
        print("strays not listed: rex could not list the open tabs")
        return 1

    unanswered = dict.fromkeys("strays not listed: rex could not tell where tab " + label + " works" for label, folders in panes if folders is None)

    if unanswered:
        print(*unanswered, sep="\n")
        return 1

    owned = owned_paths(board.load_all())
    worked_in = [folder for _, folders in panes if folders for folder in folders]
    main_checkouts = {checkouts.worktrees(path)[0]["worktree"] for path in owned if os.path.isdir(path) and checkouts.worktrees(path)}

    for main_checkout in sorted(main_checkouts):
        for entry in checkouts.worktrees(main_checkout)[1:]:
            if any(is_within(path, entry["worktree"]) for path in owned) or works_within(worked_in, entry["worktree"]):
                continue

            branch = entry.get("branch", "").removeprefix(BRANCH_PREFIX) or "detached"
            locked = ["locked"] if "locked" in entry else []
            print(board.SEPARATOR.join(["stray " + entry["worktree"], branch, *locked]))

    return 0


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(description="Remove finished tracks' checkouts, or list worktrees no track owns.")
    subcommands = commands.add_subparsers(dest="command", required=True)
    clean = subcommands.add_parser("clean", help="remove checkouts of tracks whose pull requests are merged or closed")
    clean.add_argument("area", nargs="?", type=board.area_name)
    subcommands.add_parser("strays", help="list worktrees of known repositories that no track or tab owns")

    return commands


def main(arguments: list[str]) -> int:
    options = parser().parse_args(arguments)

    return cleanup(options.area or "") if options.command == "clean" else strays()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
