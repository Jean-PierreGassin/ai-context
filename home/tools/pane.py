import contextlib
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
from typing import Any

from changes import try_git

PANE = os.environ.get("REX_BLOCK", "")


class NoPaneError(Exception):
    pass


def rex(*arguments: str) -> Any:
    try:
        result = subprocess.run(["rex", *arguments], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise NoPaneError(getattr(error, "stderr", "") or str(error)) from error

    return json.loads(result.stdout) if "--json" in arguments else result.stdout


def show(label: str, log: str) -> str:
    for block in rex("block", "ls", "-s", PANE, "--json")["blocks"]:
        if block["label"] == label:
            rex("block", "close", block["block_id"])

    place = f"split -b {PANE} --split=below --ratio=30 --focus=false --shell=none --json --label".split()
    place += [label, "--", "tail", "-n", "+1", "-f", log]

    return rex(*place)["block_ids"][0]


def run(name: str, command: list[str]) -> int:
    pane = ""
    code = 0
    settings = os.environ | {"PYTHONUNBUFFERED": "1"}

    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: sys.exit("stopped"))

    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=settings)
    except OSError as error:
        raise SystemExit(str(error)) from error

    with tempfile.NamedTemporaryFile() as log:
        try:
            with contextlib.suppress(NoPaneError):
                pane = show(f"agent: {name}", log.name) if PANE else ""

            for line in process.stdout or []:
                for target in (log, sys.stdout.buffer):
                    target.write(line)
                    target.flush()

            code = process.wait()
        finally:
            process.terminate()

            if pane and code == 0:
                with contextlib.suppress(NoPaneError):
                    rex("block", "close", pane)

    return code


def move(folder: str, label: str) -> int:
    shared = try_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")

    if not shared:
        raise SystemExit(f"{folder} is not in a Git repository.")

    if not PANE:
        return 0

    name = pathlib.Path(shared).parent.name
    here = rex("whoami", "--json")
    rex("window", "rename", here["window_id"], label)
    sessions = rex("ls", "--json")["sessions"]
    homes = [session["session_id"] for session in sessions if session["label"].lower() == name.lower()]

    if here["session_id"] not in homes:
        home = homes[0] if homes else rex("new", name, "--json", "--", "true")["session_id"]
        rex("window", "move", here["window_id"], "-s", here["session_id"], "--to", home, "--focus")

    return 0


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["run", label, "--", *command] if command:
            sys.exit(run(label, command))
        case ["move", folder, label]:
            sys.exit(move(folder, label))
        case _:
            sys.exit("usage: pane.py run <label> -- <command> | pane.py move <repository folder> <label>")
