#!/usr/bin/env python3
from __future__ import annotations

import base64
import importlib
import json
import pathlib
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

INSTALL_ROOT_DEPTH = 4
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))

locations = importlib.import_module("agent_hooks.locations")

CONFIG_NAME = "write-ticket"
SETTINGS = ("jira-site", "jira-email-command", "jira-token-command")
USAGE = "usage: to-board.py <ticket key>"


class Refused(Exception):
    pass


def configured() -> dict[str, str]:
    values = {}

    for line in locations.config_lines(CONFIG_NAME):
        name, _, value = line.strip().partition(" ")

        if name in SETTINGS and value.strip():
            values[name] = value.strip()

    return values


def credential(setting: str, command: str) -> str:
    ran = subprocess.run(["sh", "-c", command], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)

    if ran.returncode != 0 or not ran.stdout.strip():
        raise Refused(setting + " failed: " + (ran.stderr.strip() or "it printed nothing"))

    return ran.stdout.strip()


class Jira:
    def __init__(self, site: str, email: str, token: str) -> None:
        self.site = site.rstrip("/")
        self.authorization = "Basic " + base64.b64encode((email + ":" + token).encode()).decode()

    def call(self, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        request_timeout_seconds = 30
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": self.authorization, "Accept": "application/json", "Content-Type": "application/json"}
        request = urllib.request.Request(self.site + path, data=data, headers=headers, method="POST" if data else "GET")

        with urllib.request.urlopen(request, timeout=request_timeout_seconds) as response:
            payload = response.read()

            return response.status, json.loads(payload) if payload else {}


def in_backlog(jira: Jira, board_id: int, key: str) -> bool:
    query = urllib.parse.urlencode({"jql": "key=" + key})
    _, backlog = jira.call("/rest/software/1.0/board/" + str(board_id) + "/backlog?" + query)

    return any(issue.get("key") == key for issue in backlog.get("issues") or [])


def move(jira: Jira, board: dict[str, Any], key: str) -> str:
    multi_status = 207
    first_failing_status = 300
    status, answer = jira.call("/rest/agile/1.0/board/" + str(board["id"]) + "/issue", {"issues": [key]})
    failed = [entry for entry in (answer.get("entries") or []) if entry.get("status", 0) >= first_failing_status] if status == multi_status else []

    if failed:
        raise Refused("Jira did not move " + key + " onto " + board["name"] + ": " + "; ".join(", ".join(entry.get("errors") or [str(entry.get("status"))]) for entry in failed))

    return "moved " + key + " from the backlog onto " + board["name"]


def to_board(jira: Jira, key: str) -> str:
    project = key.rsplit("-", 1)[0]
    _, listing = jira.call("/rest/agile/1.0/board?projectKeyOrId=" + urllib.parse.quote(project))
    boards = listing.get("values") or []
    checked, errors = [], []

    for board in boards:
        try:
            holds_it = in_backlog(jira, board["id"], key)
        except urllib.error.HTTPError as error:
            errors.append(board["name"] + ": " + str(error))
            continue

        if holds_it:
            return move(jira, board, key)

        checked.append(board["name"])

    if not checked and errors:
        raise Refused("Jira refused every backlog check: " + "; ".join(errors))

    return key + " is in no board's backlog (checked " + ", ".join(checked) + ")" if checked else "no " + project + " board has a backlog to move " + key + " from"


def main(arguments: list[str]) -> int:
    credential_settings = SETTINGS[1:]

    if len(arguments) != 1:
        print(USAGE, file=sys.stderr)
        return 2

    values = configured()

    if len(values) < len(SETTINGS):
        print("to-board.py: set jira-site, jira-email-command and jira-token-command in " + str(locations.config_file(CONFIG_NAME)) + ", each command printing its value", file=sys.stderr)
        return 1

    try:
        jira = Jira(values["jira-site"], *(credential(setting, values[setting]) for setting in credential_settings))
        print(to_board(jira, arguments[0]))
    except Refused as refusal:
        print("to-board.py: " + str(refusal), file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, ValueError) as error:
        print("to-board.py: Jira could not be reached or answered badly: " + str(error), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
