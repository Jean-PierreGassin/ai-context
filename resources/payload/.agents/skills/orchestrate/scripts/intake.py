#!/usr/bin/env python3
from __future__ import annotations

import importlib
import json
import pathlib
import shlex
import subprocess
import sys
from typing import Any

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
locations = importlib.import_module("agent_hooks.locations")
state = importlib.import_module("agent_hooks.state")

INTAKE_KEYWORD = "intake"
SEEN_NAME = "intake-seen"
COMMAND_TIMEOUT_SECONDS = 60
GITHUB_PAGE_SIZE = "100"
SOURCE_ARGUMENT_COUNTS = {"jira": 2, "github": 1}
SOURCE_USAGE = "intake lines are `intake jira <browse url> <jql>` or `intake github <search>`"
USAGE = "usage: intake.py"
USAGE_STATUS = 2


def run_json(command: list[str]) -> Any:
    try:
        ran = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=COMMAND_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None

    if ran.returncode != 0:
        return None

    try:
        return json.loads(ran.stdout)
    except json.JSONDecodeError:
        return None


def jira_items(browse_url: str, query: str) -> list[tuple[str, str, str]] | None:
    found = run_json(["acli", "jira", "workitem", "search", "--jql", query, "--fields", "key,summary,status", "--paginate", "--json"])

    if not isinstance(found, list):
        return None

    return [jira_item(browse_url, item) for item in found if isinstance(item, dict) and item.get("key")]


def jira_item(browse_url: str, item: dict[str, Any]) -> tuple[str, str, str]:
    fields = item.get("fields") or {}
    status = (fields.get("status") or {}).get("name", "")
    line = board.SEPARATOR.join(["jira", item["key"] + " " + status, fields.get("summary", ""), browse_url.rstrip("/") + "/" + item["key"]])

    return "jira:" + item["key"], status, line


def github_items(query: str) -> list[tuple[str, str, str]] | None:
    found = run_json(["gh", "api", "-X", "GET", "search/issues", "-f", "q=" + query, "-f", "sort=updated", "-f", "order=desc", "-f", "per_page=" + GITHUB_PAGE_SIZE])

    if not isinstance(found, dict) or not isinstance(found.get("items"), list):
        return None

    return [("github:" + item["html_url"], item.get("updated_at", ""), board.SEPARATOR.join(["github", item.get("title", ""), item["html_url"]])) for item in found["items"] if item.get("html_url")]


def words_of(line: str) -> list[str]:
    try:
        return shlex.split(line, comments=True)
    except ValueError:
        return []


def sources() -> tuple[list[tuple[str, list[str]]], list[str]]:
    numbered = [(number, line) for number, line in enumerate(locations.config_lines(board.STATE_NAME), start=1) if line.split(maxsplit=1)[:1] == [INTAKE_KEYWORD]]
    parsed = [(number, words_of(line)[1:]) for number, line in numbered]
    valid = [(words[0], words[1:]) for _, words in parsed if words and SOURCE_ARGUMENT_COUNTS.get(words[0]) == len(words) - 1]
    invalid = ["line " + str(number) + ": " + SOURCE_USAGE for number, words in parsed if not words or SOURCE_ARGUMENT_COUNTS.get(words[0]) != len(words) - 1]

    return valid, invalid


def fetch(kind: str, arguments: list[str]) -> list[tuple[str, str, str]] | None:
    return jira_items(*arguments) if kind == "jira" else github_items(*arguments)


def fresh_lines(seen: dict[str, Any], items: list[tuple[str, str, str]]) -> list[str]:
    return [line for identity, fingerprint, line in items if seen.get(identity) != fingerprint]


def add_seen(seen: dict[str, Any], items: list[tuple[str, str, str]]) -> list[str]:
    fresh = fresh_lines(seen, items)
    seen.update({identity: fingerprint for identity, fingerprint, _ in items})

    return fresh


def replace_seen(seen: dict[str, Any], items: list[tuple[str, str, str]]) -> list[str]:
    fresh = fresh_lines(seen, items)
    seen.clear()
    seen.update({identity: fingerprint for identity, fingerprint, _ in items})

    return fresh


def main(arguments: list[str]) -> int:
    if arguments:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    configured, invalid = sources()

    if not configured and not invalid:
        print("intake: no intake lines in " + str(locations.config_file(board.STATE_NAME)) + "; " + SOURCE_USAGE, file=sys.stderr)
        return 1

    fetched = [(kind, source_arguments, fetch(kind, source_arguments)) for kind, source_arguments in configured]
    failed = ["could not read " + kind + " " + " ".join(source_arguments) for kind, source_arguments, items in fetched if items is None]
    items = [item for _, _, read in fetched if read is not None for item in read]
    seen_store = state.JsonStore(board.STATE_NAME, SEEN_NAME, locations.state_directory(board.STATE_NAME) / "intake")
    fresh = seen_store.update(lambda seen: add_seen(seen, items) if failed else replace_seen(seen, items))
    problems = [*invalid, *failed]

    print(*dict.fromkeys(fresh), sep="\n", end="\n" if fresh else "")
    print(*("intake: " + problem for problem in problems), sep="\n", end="\n" if problems else "", file=sys.stderr)

    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
