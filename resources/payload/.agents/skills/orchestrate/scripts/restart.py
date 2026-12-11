#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import os
import pathlib
import subprocess
import sys
import time

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

sessions = importlib.import_module("sessions")
session_name = importlib.import_module("agent_hooks.session_name")

START_PROMPT = "You are the orchestrator. Load the orchestrate skill and start: read every board, open the board panel, read intake and run the watcher."
TURN_ENDED_STATES = frozenset({"idle", "done"})
WAIT_LIMIT_SECONDS = 30 * 60
DEFAULT_POLL_SECONDS = 2.0
DEFAULT_SETTLE_SECONDS = 5.0


def turn_ended(block: str, poll_seconds: float) -> bool:
    deadline = time.monotonic() + WAIT_LIMIT_SECONDS

    while time.monotonic() < deadline:
        if sessions.block_state(block, block) in TURN_ENDED_STATES:
            return True

        time.sleep(poll_seconds)

    return False


def type_line(block: str, text: str) -> None:
    session_name.run_rex("send", "-b", block, text)
    session_name.run_rex("send-key", "-b", block, "enter")


def restart_when_idle(block: str, prompt: str, poll_seconds: float, settle_seconds: float) -> int:
    if not turn_ended(block, poll_seconds):
        return 1

    type_line(block, "/clear")
    time.sleep(settle_seconds)
    type_line(block, prompt)

    return 0


def main(arguments: list[str]) -> int:
    options = argparse.ArgumentParser(description="Give this orchestrator a fresh context once its turn ends, then start it again from its boards.")
    options.add_argument("--prompt", default=START_PROMPT, help="what the fresh context is asked first")
    options.add_argument("--when-idle", action="store_true", help=argparse.SUPPRESS)
    options.add_argument("--poll-seconds", type=float, default=DEFAULT_POLL_SECONDS, help=argparse.SUPPRESS)
    options.add_argument("--settle-seconds", type=float, default=DEFAULT_SETTLE_SECONDS, help=argparse.SUPPRESS)
    chosen = options.parse_args(arguments)
    block = os.environ.get("REX_BLOCK", "")

    if not block:
        print("restart: run it from the orchestrator's own Rex pane (REX_BLOCK is not set)", file=sys.stderr)
        return 1

    if chosen.when_idle:
        return restart_when_idle(block, chosen.prompt, chosen.poll_seconds, chosen.settle_seconds)

    waiting = [sys.executable, str(SCRIPT_PATH), "--when-idle", "--prompt", chosen.prompt, "--poll-seconds", str(chosen.poll_seconds), "--settle-seconds", str(chosen.settle_seconds)]
    subprocess.Popen(waiting, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    print("restart queued: " + block + " clears its context once its turn ends, then gets its start prompt")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
