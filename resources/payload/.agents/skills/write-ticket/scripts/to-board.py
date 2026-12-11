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
REQUEST_TIMEOUT_SECONDS = 30
USAGE = "usage: to-board.py <ticket key>"


def settings() -> dict[str, str]:
    found = {}

    for line in locations.config_lines(CONFIG_NAME):
        name, _, value = line.strip().partition(" ")

        if name in SETTINGS and value.strip():
            found[name] = value.strip()

    return found


def command_output(command: str) -> str:
    ran = subprocess.run(["sh", "-c", command], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)

    return ran.stdout.strip() if ran.returncode == 0 else ""


class Jira:
    def __init__(self, site: str, email: str, token: str) -> None:
        self.site = site.rstrip("/")
        self.authorization = "Basic " + base64.b64encode((email + ":" + token).encode()).decode()

    def call(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": self.authorization, "Accept": "application/json", "Content-Type": "application/json"}
        request = urllib.request.Request(self.site + path, data=data, headers=headers, method="POST" if data else "GET")

        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            payload = response.read()

        return json.loads(payload) if payload else {}


def in_backlog(jira: Jira, board_id: int, key: str) -> bool:
    query = urllib.parse.urlencode({"jql": "key=" + key, "fields": "status"})

    return bool(jira.call("/rest/agile/1.0/board/" + str(board_id) + "/backlog?" + query).get("total"))


def to_board(jira: Jira, key: str) -> str:
    project = key.rsplit("-", 1)[0]
    boards = jira.call("/rest/agile/1.0/board?projectKeyOrId=" + urllib.parse.quote(project)).get("values") or []

    for found in boards:
        if in_backlog(jira, found["id"], key):
            jira.call("/rest/agile/1.0/board/" + str(found["id"]) + "/issue", {"issues": [key]})
            return "moved " + key + " from the backlog onto " + found["name"]

    return key + " is already on " + " and ".join(found["name"] for found in boards) if boards else "no board shows " + project + " tickets"


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print(USAGE, file=sys.stderr)
        return 2

    found = settings()
    credentials = [command_output(found[name]) for name in SETTINGS[1:] if name in found]

    if len(found) < len(SETTINGS) or not all(credentials):
        print("to-board.py: set jira-site, jira-email-command and jira-token-command in " + str(locations.config_file(CONFIG_NAME)) + ", each command printing its value", file=sys.stderr)
        return 1

    try:
        print(to_board(Jira(found["jira-site"], *credentials), arguments[0]))
    except (urllib.error.URLError, OSError, ValueError) as error:
        print("to-board.py: Jira refused the move: " + str(error), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
