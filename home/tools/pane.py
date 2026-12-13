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
        result = subprocess.run(["rex", *arguments], capture_output=True, text=True, check=True, timeout=10)

        return json.loads(result.stdout) if "--json" in arguments else result.stdout
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise NoPaneError(getattr(error, "stderr", "") or str(error)) from error


def own_tab() -> dict[str, str]:
    found = rex("whoami", "--json")

    if "window_id" not in found:
        raise NoPaneError("this pane no longer exists")

    return found


def show(label: str, log: str) -> str:
    tab = own_tab()["window_id"]

    for block in rex("block", "ls", "-s", PANE, "-w", tab, "--json")["blocks"]:
        if block.get("label") == label:
            rex("block", "close", block["block_id"])

    place = f"split -b {PANE} --split=below --ratio=30 --focus=false --shell=none --json --label".split()
    place += [label, "--", "tail", "-n", "+1", "-f", log]

    return rex(*place)["block_ids"][0]


def stop(process: int) -> None:
    listed = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=False).stdout
    parents = [line.split() for line in listed.splitlines()]
    family = [str(process)]

    for parent in family:
        family += [child for child, its_parent in parents if its_parent == parent]

    for member in family:
        with contextlib.suppress(OSError):
            os.kill(int(member), signal.SIGTERM)


def run(name: str, command: list[str]) -> int:
    pane = ""
    code = None
    signal_base = 128
    most = 65536
    settings = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}

    try:
        process = subprocess.Popen(command, env=os.environ | {"PYTHONUNBUFFERED": "1"}, **settings)
    except OSError as error:
        raise SystemExit(str(error)) from error

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda *_: sys.exit("stopped"))

    with tempfile.NamedTemporaryFile(delete=False) as log:
        try:
            with contextlib.suppress(NoPaneError):
                pane = show(f"agent: {name}", log.name) if PANE else ""

            while part := os.read(process.stdout.fileno(), most):
                for target in (log, sys.stdout.buffer):
                    target.write(part)
                    target.flush()

            code = process.wait()
        finally:
            if code is None:
                stop(process.pid)

            if not pane or not code:
                pathlib.Path(log.name).unlink()

            if pane and not code:
                with contextlib.suppress(NoPaneError):
                    rex("block", "close", pane)

    return code if code >= 0 else signal_base - code


def move(folder: str, label: str) -> int:
    shared = try_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")

    if not shared:
        raise SystemExit(f"{folder} is not in a Git repository.")

    if not PANE:
        return 0

    path = pathlib.Path(shared)
    name = path.parent.name if path.name == ".git" else path.stem
    here = own_tab()
    rex("window", "rename", here["window_id"], label)
    sessions = rex("ls", "--json")["sessions"]
    homes = [session["session_id"] for session in sessions if (session.get("label") or "").lower() == name.lower()]

    if here["session_id"] not in homes:
        home = homes[0] if homes else rex("new", name, "--json", "--", "true")["session_id"]
        rex("window", "move", here["window_id"], "-s", here["session_id"], "--to", home, "--focus")

    return 0


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["run", label, "--", *command] if command:
            sys.exit(run(label, command))
        case ["move", folder, label]:
            try:
                sys.exit(move(folder, label))
            except NoPaneError as error:
                sys.exit(f"The tab stays where it is: {error}")
        case _:
            sys.exit("usage: pane.py run <label> -- <command> | pane.py move <repository folder> <label>")
