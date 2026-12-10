#!/usr/bin/env python3
from __future__ import annotations

import importlib
import pathlib
import sys
from typing import Any

SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parent))

sessions = importlib.import_module("sessions")
session_name = sessions.session_name

TAB_GROUPS = (("blocked", "error"), ("done", "idle"), ("working",), (sessions.RUNNING,), (sessions.UNKNOWN,), (sessions.NO_AGENT,))
USAGE = "usage: arrange.py"
USAGE_STATUS = 2


def tab_rank(session: str, window: dict[str, Any]) -> tuple[int, str]:
    answers = {block: sessions.status_answer(session, block) for block in sessions.window_blocks(window)}
    state = sessions.tab_state([sessions.answered_state(session, block, answer) for block, answer in answers.items()])

    return next(index for index, group in enumerate(TAB_GROUPS) if state in group), sessions.latest_at(list(answers.values()))


def ordered(ranked: list[tuple[str, tuple[int, str]]]) -> list[str]:
    newest_first = sorted(ranked, key=lambda item: item[1][1], reverse=True)

    return [identity for identity, _ in sorted(newest_first, key=lambda item: item[1][0])]


def moves(current: list[str], wanted: list[str]) -> list[tuple[str, int]]:
    order = list(current)
    planned = []

    for position, identity in enumerate(wanted, start=1):
        if order[position - 1] != identity:
            order.remove(identity)
            order.insert(position - 1, identity)
            planned.append((identity, position))

    return planned


def arrange_session(session: str) -> tuple[list[str], tuple[int, str]] | None:
    listing = session_name.rex_json("window", "ls", "-s", session, "--json")

    if "windows" not in listing:
        return None

    windows = [window for window in listing["windows"] or [] if isinstance(window, dict)]
    ranked = [(str(window.get("window_id")), tab_rank(session, window)) for window in windows]

    for window_id, position in moves([identity for identity, _ in ranked], ordered(ranked)):
        session_name.run_rex("window", "move", "-s", session, window_id, "--index", str(position))

    ranks = [rank for _, rank in ranked]
    best = (min(group for group, _ in ranks), max(latest for _, latest in ranks)) if ranks else (len(TAB_GROUPS), "")

    return [identity for identity, _ in ranked], best


def arrange() -> int:
    own_window = sessions.own_window_id()
    listed = session_name.rex_json("session", "list", "--json").get("sessions")

    if listed is None:
        print("arrange.py: could not list Rex sessions", file=sys.stderr)
        return 1

    session_ids = [str(session.get("session_id")) for session in listed if isinstance(session, dict)]
    arranged = {session: arrange_session(session) for session in session_ids}

    if not own_window or None in arranged.values():
        return 0

    first = -1
    ranked = [(session, (first, "") if own_window in windows else best) for session, (windows, best) in arranged.items()]

    for session, position in moves(session_ids, ordered(ranked)):
        session_name.run_rex("session", "move", session, "--index", str(position))

    return 0


def main(arguments: list[str]) -> int:
    if arguments:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    return arrange()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
