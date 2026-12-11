#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import pathlib
import sys
import time
from typing import Any

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
locations = importlib.import_module("agent_hooks.locations")
state = importlib.import_module("agent_hooks.state")

LEDGER_NAME = "trust"
PROMOTE_KEYWORD = "promote-after"
CLEAN = "clean"
CHECK_ADDED = "check-added"
DEMOTING = ("corrected", "reverted", "post-merge-fix")
OUTCOMES = (CLEAN, CHECK_ADDED, *DEMOTING)
LOWEST_LEVEL = 0
HIGHEST_LEVEL = 3


def ledger_store() -> Any:
    return state.JsonStore(board.STATE_NAME, LEDGER_NAME)


def promote_after(lines: list[str]) -> int:
    default_promote_after = 5
    counts = [words[1] for words in (line.split() for line in lines) if len(words) == 2 and words[0] == PROMOTE_KEYWORD and words[1].isdigit() and int(words[1]) > 0]

    return int(counts[-1]) if counts else default_promote_after


def is_current(configured: int, record: dict[str, Any]) -> bool:
    return record.get("base") == configured and isinstance(record.get("level"), int)


def effective_level(configured: int, record: dict[str, Any]) -> int:
    return min(max(record["level"], LOWEST_LEVEL), HIGHEST_LEVEL) if is_current(configured, record) else configured


def category_record(ledger: dict[str, Any], name: str, configured: int) -> dict[str, Any]:
    records = ledger.setdefault("categories", {})

    if not is_current(configured, records.get(name, {})):
        records[name] = {"base": configured, "level": configured, "clean": 0}

    return records[name]


def move(ledger: dict[str, Any], name: str, configured: int, step: int, reason: str) -> str:
    record = category_record(ledger, name, configured)
    before = record["level"]
    after = min(max(before + step, LOWEST_LEVEL), HIGHEST_LEVEL)
    record.update(level=after, clean=0)

    if after == before:
        return name + " stays L" + str(before) + ": " + reason

    ledger.setdefault("moves", []).append({"at": time.time(), "category": name, "from": before, "to": after, "reason": reason})

    return name + " moved L" + str(before) + " -> L" + str(after) + ": " + reason


def apply_outcome(ledger: dict[str, Any], name: str, configured: int, outcome: str, what: str, evidence: str, needed: int) -> str:
    record = category_record(ledger, name, configured)
    level = record["level"]

    if outcome in DEMOTING:
        return move(ledger, name, configured, 1, outcome + ": " + what)

    if outcome == CHECK_ADDED:
        return name + " stays L" + str(level) + ": not counted, the feedback is now a check"

    if not evidence:
        return name + " stays L" + str(level) + ": not counted, a clean delivery needs verification evidence"

    if level == LOWEST_LEVEL:
        return name + " stays L" + str(level) + ": already the lowest level"

    record["clean"] = int(record.get("clean", 0)) + 1

    if record["clean"] >= needed:
        return move(ledger, name, configured, -1, str(needed) + " clean deliveries with proof")

    return name + " stays L" + str(level) + ": " + str(record["clean"]) + " of " + str(needed) + " clean deliveries toward L" + str(level - 1)


def summary_line(name: str, configured: int, record: dict[str, Any], needed: int) -> str:
    level = effective_level(configured, record)
    progress = ", " + str(record.get("clean", 0) if is_current(configured, record) else 0) + " of " + str(needed) + " clean deliveries toward L" + str(level - 1) if level > LOWEST_LEVEL else ""

    return name + " L" + str(level) + (" (L" + str(configured) + " in config)" if level != configured else "") + progress


def main(arguments: list[str]) -> int:
    gate = importlib.import_module("gate")
    options = argparse.ArgumentParser(description="Move a gate category's level from how its deliveries went.")
    commands = options.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="record how one delivery in a category went")
    record.add_argument("category")
    record.add_argument("outcome", choices=OUTCOMES)
    record.add_argument("what", help="one line: the ticket and what happened")
    record.add_argument("--evidence", default="", help="the verification that proved a clean delivery")
    commands.add_parser("show", help="print each category's level and progress")
    chosen = options.parse_args(arguments)
    lines = locations.config_lines(board.STATE_NAME)
    categories, _, _ = gate.parse_rules(lines)
    configured = {category.name: category.level for category in categories}
    needed = promote_after(lines)

    if chosen.command == "show":
        ledger = ledger_store().load()
        print(*(summary_line(name, level, ledger.get("categories", {}).get(name, {}), needed) for name, level in configured.items()), sep="\n")
        return 0

    if chosen.category not in configured:
        print("trust: no category " + chosen.category + " in the gate rules", file=sys.stderr)
        return 1

    print(ledger_store().update(lambda ledger: apply_outcome(ledger, chosen.category, configured[chosen.category], chosen.outcome, chosen.what, chosen.evidence, needed)))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
