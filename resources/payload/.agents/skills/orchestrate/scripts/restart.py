#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime
import fcntl
import importlib
import os
import pathlib
import re
import subprocess
import sys
import time

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

sessions = importlib.import_module("sessions")
board = importlib.import_module("board")
locations = importlib.import_module("agent_hooks.locations")
session_name = importlib.import_module("agent_hooks.session_name")

PROMPT_MARK = "\u276f"


def draft_typed(block: str) -> bool:
    dim_text = re.compile(r"\x1b\[2m.*?(\x1b\[0m|$)")
    escape = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
    screen = session_name.run_rex("capture", "-b", block, "--format=vt")

    if screen is None or screen.returncode != 0:
        return True

    prompt_lines = [line for line in screen.stdout.splitlines() if PROMPT_MARK in line]

    if not prompt_lines:
        return False

    after_mark = prompt_lines[-1].split(PROMPT_MARK, 1)[1]
    undimmed = dim_text.sub("", after_mark)

    return bool(escape.sub("", undimmed).strip())


def agent_idle(block: str) -> bool:
    turn_ended_states = frozenset({"idle", "done"})
    records = [record for record in sessions.status_answer(block, block).get("records") or [] if isinstance(record, dict) and "id" not in record]

    if not records:
        return False

    return records[0].get("state") in turn_ended_states


def turn_ended(block: str, poll_seconds: float) -> bool:
    wait_limit_seconds = datetime.timedelta(minutes=30).total_seconds()
    deadline = time.monotonic() + wait_limit_seconds

    while time.monotonic() < deadline:
        if agent_idle(block) and not draft_typed(block):
            return True

        time.sleep(poll_seconds)

    return False


def type_line(block: str, text: str) -> bool:
    for arguments in (("send", "-b", block, text), ("send-key", "-b", block, "enter")):
        typed = session_name.run_rex(*arguments)

        if typed is None or typed.returncode != 0:
            return False

    return True


def restart_when_idle(block: str, prompt: str, poll_seconds: float, settle_seconds: float) -> int:
    if not turn_ended(block, poll_seconds):
        print("restart: " + block + " was still busy or holding a draft after 30 minutes, so the context was kept", file=sys.stderr)
        return 1

    if not type_line(block, "/clear"):
        print("restart: could not type /clear into " + block + ", so the context was kept", file=sys.stderr)
        return 1

    time.sleep(settle_seconds)

    if not turn_ended(block, poll_seconds):
        print("restart: cleared " + block + " but the user kept a draft there for 30 minutes, so it got no start prompt", file=sys.stderr)
        return 1

    if not type_line(block, prompt):
        print("restart: cleared " + block + " but could not type its start prompt, so it is waiting at an empty prompt", file=sys.stderr)
        return 1

    return 0


def queue(block: str, waiting: list[str]) -> bool:
    directory = locations.state_directory(board.STATE_NAME)
    directory.mkdir(parents=True, exist_ok=True)

    with open(directory / "restart.lock", "a+") as lock, open(directory / "restart.log", "a") as log:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False

        log.write(time.strftime("%Y-%m-%dT%H:%M:%S%z") + " queued for " + block + "\n")
        log.flush()
        subprocess.Popen(waiting, stdin=lock, stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)

    return True


def main(arguments: list[str]) -> int:
    start_prompt = "You are the orchestrator. Load the orchestrate skill and start: read every board, open the board panel, read intake and run the watcher."
    default_poll_seconds = 2.0
    default_settle_seconds = 5.0
    options = argparse.ArgumentParser(description="Give this orchestrator a fresh context once its turn ends, then start it again from its boards.")
    options.add_argument("--prompt", default=start_prompt, help="what the fresh context is asked first")
    options.add_argument("--when-idle", action="store_true", help=argparse.SUPPRESS)
    options.add_argument("--poll-seconds", type=float, default=default_poll_seconds, help=argparse.SUPPRESS)
    options.add_argument("--settle-seconds", type=float, default=default_settle_seconds, help=argparse.SUPPRESS)
    chosen = options.parse_args(arguments)
    block = os.environ.get("REX_BLOCK", "")

    if not block:
        print("restart: run it from the orchestrator's own Rex pane (REX_BLOCK is not set)", file=sys.stderr)
        return 1

    if chosen.when_idle:
        return restart_when_idle(block, chosen.prompt, chosen.poll_seconds, chosen.settle_seconds)

    waiting = [sys.executable, str(SCRIPT_PATH), "--when-idle", "--prompt", chosen.prompt, "--poll-seconds", str(chosen.poll_seconds), "--settle-seconds", str(chosen.settle_seconds)]

    if not queue(block, waiting):
        print("restart already queued for " + block)
        return 0

    print("restart queued: " + block + " clears its context once its turn ends, then gets its start prompt")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
