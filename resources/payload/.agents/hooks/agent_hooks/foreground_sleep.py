from __future__ import annotations

import math
import re
from typing import Any

from agent_hooks import event, shell

REASON = (
    "Claude Code blocks a foreground sleep. Run the wait with run_in_background and continue when it finishes, "
    "or use Monitor with an until-loop on the condition you are waiting for."
)
SHORTEST_BLOCKED_SECONDS = 2
DURATION = re.compile(r"(?P<number>\d+(?:\.\d*)?|\.\d+)(?P<unit>[smhd]?)")
UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}
LOOP_KEYWORDS = {"while", "until"}
KEYWORD_POSITIONS = {"do", "then", "else", "elif", "{", "!"}


def seconds(arguments: list[str]) -> float:
    total = 0.0

    for argument in arguments:
        duration = DURATION.fullmatch(argument)

        if duration is None:
            return math.inf

        total += float(duration.group("number")) * UNIT_SECONDS[duration.group("unit")]

    return total


def has_wait_loop(script: str) -> bool:
    previous: shell.Word | str | None = None

    for token in shell.tokens(shell.without_heredocs(script)):
        at_command_start = previous is None or isinstance(previous, str) or previous.text in KEYWORD_POSITIONS

        if isinstance(token, shell.Word) and not token.quoted and token.text in LOOP_KEYWORDS and at_command_start:
            return True

        previous = token

    return False


def waits_in_foreground(tool_input: dict[str, Any], working_directory: str) -> bool:
    command_line = str(tool_input.get("command", ""))

    if tool_input.get("run_in_background"):
        return False

    simple_commands = list(shell.nested_commands(command_line, working_directory))
    sleeps = [command for command in simple_commands if command.name == "sleep"]

    if not sleeps:
        return False

    scripts = [command_line, *filter(None, map(shell.inline_script, simple_commands))]

    if any(has_wait_loop(script) for script in scripts):
        return True

    return sum(seconds(command.words[1:]) for command in sleeps) >= SHORTEST_BLOCKED_SECONDS


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()

    if waits_in_foreground(hook_event.get("tool_input", {}), str(hook_event.get("cwd") or "/")):
        event.deny(REASON)

    return 0
