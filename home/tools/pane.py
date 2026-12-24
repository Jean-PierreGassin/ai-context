import contextlib
import os
import pathlib
import re
import signal
import subprocess
import sys
import tempfile

import tabs
from changes import try_git
from panes import PANE, NoPaneError, finish, own_tab, rex, show


def stop(process: int) -> None:
    listed = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=False).stdout
    parents = [line.split() for line in listed.splitlines()]
    family = [str(process)]

    for parent in family:
        family += [child for child, its_parent in parents if its_parent == parent]

    for member in family:
        with contextlib.suppress(OSError):
            os.kill(int(member), signal.SIGTERM)


def run(kind: str, name: str, command: list[str]) -> int:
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
                pane = show(kind, name, log.name) if PANE else ""

            while part := os.read(process.stdout.fileno(), most):
                for target in (log, sys.stdout.buffer):
                    target.write(part)
                    target.flush()

            code = process.wait()
        finally:
            if code is None:
                stop(process.pid)

            with contextlib.suppress(NoPaneError):
                finish(pane, name, log.name, code) if pane else pathlib.Path(log.name).unlink()

    return code if code >= 0 else signal_base - code


def rename_thread(title: str) -> str:
    thread = os.environ.get("AMP_CURRENT_THREAD_ID")

    if not thread:
        return ""

    command = ["amp", "threads", "rename", thread, title]

    try:
        subprocess.run(command, capture_output=True, text=True, check=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        return f"The thread keeps its title: {(getattr(error, 'stderr', '') or str(error)).strip()}"

    return ""


def name_chat(folder: str, title: str) -> int:
    most_words = 4

    if re.search(r"\b[A-Za-z]\w*-\d|#\d", title) or len(title.split()) > most_words:
        raise SystemExit(
            "Give a title of one to four plain words that says what the chat is for, without a ticket number."
        )

    problem = rename_thread(title) if title else ""

    if PANE:
        move(folder, title)

    if problem:
        raise SystemExit(problem)

    return 0


def move(folder: str, title: str = "") -> None:
    shared = try_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")

    if not shared:
        raise SystemExit(f"{folder} is not in a Git repository.")

    path = pathlib.Path(shared)
    name = path.parent.name if path.name == ".git" else path.stem
    here = own_tab()

    if title:
        tabs.retitle(here["window_id"], title)

    sessions = rex("ls", "--json")["sessions"]
    homes = [session["session_id"] for session in sessions if (session.get("label") or "").lower() == name.lower()]

    if here["session_id"] not in homes:
        home = homes[0] if homes else rex("new", name, "--json", "--", "true")["session_id"]
        was_on_screen = tabs.is_on_screen(here["window_id"], here["session_id"])
        rex("window", "move", here["window_id"], "-s", here["session_id"], "--to", home)

        if was_on_screen:
            tabs.show(here["window_id"], home)


if __name__ == "__main__":
    match sys.argv[1:]:
        case [("run" | "follow") as kind, label, "--", *command] if command:
            sys.exit(run(kind, label, command))
        case ["move", folder, *title]:
            try:
                sys.exit(name_chat(folder, " ".join(title)))
            except NoPaneError as error:
                sys.exit(f"The tab stays where it is: {error}")
        case _:
            sys.exit("usage: pane.py run|follow <label> -- <command> | pane.py move <repository folder> [title]")
