from __future__ import annotations

import argparse
import importlib
import json
import math
import pathlib
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "resources" / "payload" / ".agents" / "hooks"))

health = importlib.import_module("agent_hooks.health")
hooks = importlib.import_module("agent_hooks.main")

DAY_SECONDS = 24 * 60 * 60
WEEK_DAYS = 7
MEDIAN = 0.5
HIGH_PERCENTILE = 0.95
CONFIGURED_HOOK = re.compile(r"\.agents/hooks/([A-Za-z0-9_.-]+)\.sh\"?(?:[ \t]+([a-z][a-z-]*)(?=\s|$))?")
COUNTED_OUTCOMES = ("skipped", "crashed", "timed out", "blocked", "findings")
UNTIMED_OUTCOMES = {"skipped", "timed out"}
COLUMNS = ["HOOK", "DAY", "WEEK", "SKIPPED", "CRASHED", "TIMED OUT", "BLOCKED", "FINDINGS", "P50 MS", "P95 MS"]


def log_entries(paths: list[pathlib.Path]) -> list[dict[str, Any]]:
    entries = []

    for path in paths:
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue

        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue

            if isinstance(entry, dict) and isinstance(entry.get("hook"), str):
                entries.append(entry)

    return entries


def seconds_ago(entry: dict[str, Any], now: float) -> float:
    try:
        return now - datetime.fromisoformat(str(entry["time"])).timestamp()
    except (KeyError, ValueError):
        return math.inf


def unreaped_runs() -> list[dict[str, Any]]:
    return [{"time": health.timestamp(run.started), "hook": run.hook, "duration_ms": 0, "outcome": "timed out"} for _, run in health.unfinished_runs()]


def percentile(durations: list[int], share: float) -> str:
    if not durations:
        return "-"

    ordered = sorted(durations)

    return str(ordered[max(0, math.ceil(share * len(ordered)) - 1)])


def hook_commands(path: pathlib.Path) -> list[tuple[str, bool]]:
    try:
        settings = json.loads(path.read_text())
    except (OSError, ValueError):
        return []

    events = settings.get("hooks") if isinstance(settings, dict) else None
    entries = [entry for event_entries in (events.values() if isinstance(events, dict) else []) if isinstance(event_entries, list) for entry in event_entries]
    commands = [hook for entry in entries if isinstance(entry, dict) and isinstance(entry.get("hooks"), list) for hook in entry["hooks"]]

    return [(str(command.get("command", "")), bool(command.get("if"))) for command in commands if isinstance(command, dict)]


def configured_hooks(settings_paths: list[pathlib.Path]) -> dict[str, bool]:
    found_hooks = ((CONFIGURED_HOOK.search(command), is_conditional) for path in settings_paths for command, is_conditional in hook_commands(path))
    configured: dict[str, bool] = {}

    for found, is_conditional in found_hooks:
        if found:
            name, phase = found.groups()
            hook_label = hooks.label(name, [phase] if phase and name in hooks.HOOK_MODULES else [])
            configured[hook_label] = configured.get(hook_label, True) and is_conditional

    return configured


def summary_rows(entries: list[dict[str, Any]], now: float) -> list[list[str]]:
    by_hook: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for entry in entries:
        age = seconds_ago(entry, now)

        if age <= WEEK_DAYS * DAY_SECONDS:
            by_hook[entry["hook"]].append({**entry, "age": age})

    rows = []

    for hook_label, runs in sorted(by_hook.items()):
        outcomes = [run.get("outcome") for run in runs]
        durations = [run["duration_ms"] for run in runs if run.get("outcome") not in UNTIMED_OUTCOMES and isinstance(run.get("duration_ms"), int)]
        counts = [outcomes.count(outcome) for outcome in COUNTED_OUTCOMES]
        day_runs = sum(1 for run in runs if run["age"] <= DAY_SECONDS)
        rows.append([hook_label, str(day_runs), str(len(runs)), *map(str, counts), percentile(durations, MEDIAN), percentile(durations, HIGH_PERCENTILE)])

    return rows


def table(rows: list[list[str]]) -> str:
    widths = [max(len(row[index]) for row in [COLUMNS, *rows]) for index in range(len(COLUMNS))]

    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in [COLUMNS, *rows])


def reached_hooks(now: float) -> set[str]:
    try:
        markers = list((health.directory() / "seen").iterdir())
    except OSError:
        return set()

    return {marker.name for marker in markers if now - marker.stat().st_mtime <= WEEK_DAYS * DAY_SECONDS}


def report(settings_paths: list[pathlib.Path], now: float) -> str:
    entries = log_entries([health.previous_log_path(), health.log_path()]) + unreaped_runs()
    rows = summary_rows(entries, now)
    logged = {row[0] for row in rows}
    reached = reached_hooks(now)
    configured = configured_hooks(settings_paths)
    unlogged = [(hook_label, is_conditional) for hook_label, is_conditional in configured.items() if hook_label not in logged]
    early_exits = [hook_label for hook_label, _ in unlogged if hook_label in reached]
    silent = [hook_label for hook_label, is_conditional in unlogged if hook_label not in reached and not is_conditional]
    conditional = [hook_label for hook_label, is_conditional in unlogged if hook_label not in reached and is_conditional]
    lines = ["Hook runs in " + str(health.log_path()), ""]
    lines.append(table(rows) if rows else "No runs logged in the last " + str(WEEK_DAYS) + " days.")

    if silent:
        lines += ["", "No runs in the last " + str(WEEK_DAYS) + " days: " + ", ".join(sorted(silent)) + ". Check that it is installed and reachable, or that it had nothing to check."]

    if early_exits:
        lines += ["", "Reached in the last " + str(WEEK_DAYS) + " days but exited before logging a run: " + ", ".join(sorted(early_exits)) + "."]

    if conditional:
        lines += ["", "No runs in the last " + str(WEEK_DAYS) + " days, but these run only when their condition matches: " + ", ".join(sorted(conditional)) + "."]

    return "\n".join(lines)


def main_command() -> int:
    parser = argparse.ArgumentParser(description="Summarise hook runs.")
    parser.add_argument("--settings", action="append", default=[], type=pathlib.Path)
    arguments = parser.parse_args()
    print(report(arguments.settings, time.time()))

    return 0


if __name__ == "__main__":
    sys.exit(main_command())
