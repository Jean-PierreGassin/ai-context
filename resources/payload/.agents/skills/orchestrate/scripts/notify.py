#!/usr/bin/env python3
from __future__ import annotations

import importlib
import os
import pathlib
import re
import subprocess
import sys

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))

session_name = importlib.import_module("agent_hooks.session_name")

USAGE = "usage: notify.py <title> <body>"
USAGE_STATUS = 2


def terminal_device() -> str:
    no_terminal = "?"
    block = os.environ.get("REX_BLOCK", "")
    process = session_name.rex_json("block", "call", "-b", block, "process") if block else {}
    pid = (process.get("child") or {}).get("pid")

    if not pid:
        return ""

    listed = subprocess.run(["ps", "-o", "tty=", "-p", str(pid)], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
    device = listed.stdout.strip()

    return "/dev/" + device if device.strip(no_terminal) else ""


def clean(text: str) -> str:
    control_characters = re.compile(r"[\x00-\x1f\x7f]+")

    return control_characters.sub(" ", text).strip()


def main(arguments: list[str]) -> int:
    argument_count = 2

    if len(arguments) != argument_count or not clean(arguments[0]):
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    device = terminal_device()

    if not device:
        print("notify: not in a Rex pane, so no notification was sent", file=sys.stderr)
        return 1

    title, body = clean(arguments[0]).replace(";", ","), clean(arguments[1])

    with open(device, "w", encoding="utf-8") as terminal:
        terminal.write("\x1b]777;notify;" + title + ";" + body + "\x1b\\")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
