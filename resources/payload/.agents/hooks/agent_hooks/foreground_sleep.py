from __future__ import annotations

import math
import os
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
WAIT_LOOPS = {"while", "until"}
OTHER_LOOPS = {"for", "select"}
LOOP_END = "done"
KEYWORDS = {"do", "then", "else", "elif", "if", "fi", "{", "}", "!", "case", "esac"}
BACKGROUND = "&"


def seconds(arguments: list[str]) -> float:
    total = 0.0

    for argument in shell.without_redirects(arguments):
        duration = DURATION.fullmatch(argument)

        if duration is None:
            return math.inf

        total += float(duration.group("number")) * UNIT_SECONDS[duration.group("unit")]

    return total


class Sleeps:
    def __init__(self) -> None:
        self.groups: list[list[tuple[list[str], bool]]] = [[]]
        self.loops: list[str] = []
        self.words: list[shell.Word] = []
        self.closed: list[tuple[list[str], bool]] = []

    def in_wait_loop(self) -> bool:
        return bool(WAIT_LOOPS & set(self.loops))

    def take_keywords(self) -> None:
        while self.words and self.words[0].text in WAIT_LOOPS | OTHER_LOOPS | {LOOP_END} | KEYWORDS:
            keyword = self.words.pop(0).text

            if keyword in WAIT_LOOPS | OTHER_LOOPS:
                self.loops.append(keyword)
            elif keyword == LOOP_END and self.loops:
                self.loops.pop()

    def found_in_command(self) -> list[tuple[list[str], bool]]:
        self.take_keywords()
        shell.without_prefixes(self.words, {})

        if not self.words:
            return []

        texts = [word.text for word in self.words]
        name = os.path.basename(texts[0])

        if name == "sleep":
            return [(texts[1:], self.in_wait_loop())]

        command = shell.SimpleCommand(None, texts[0], [name, *texts[1:]], [word.quoted for word in self.words], [], {}, False)
        script = shell.inline_script(command)

        return [(arguments, in_loop or self.in_wait_loop()) for arguments, in_loop in foreground_sleeps(script)] if script else []

    def finish(self, separator: str) -> None:
        found = self.closed + self.found_in_command()
        self.closed = []
        self.words.clear()

        if separator != BACKGROUND:
            self.groups[-1].extend(found)

    def read(self, script: str) -> list[tuple[list[str], bool]]:
        for token in shell.tokens(shell.without_heredocs(script)):
            if isinstance(token, shell.Word) or token in shell.REDIRECTS:
                self.words.append(token if isinstance(token, shell.Word) else shell.Word(token, False))
                continue

            self.finish(token)

            if token in shell.SUBSHELL_OPENERS:
                self.groups.append([])
            elif token == ")" and len(self.groups) > 1:
                self.closed = self.groups.pop()

        self.finish("")

        return self.groups[0]


def foreground_sleeps(script: str) -> list[tuple[list[str], bool]]:
    return Sleeps().read(script)


def waits_in_foreground(tool_input: dict[str, Any]) -> bool:
    if tool_input.get("run_in_background"):
        return False

    sleeps = foreground_sleeps(str(tool_input.get("command", "")))

    if any(in_loop for _, in_loop in sleeps):
        return True

    return bool(sleeps) and sum(seconds(arguments) for arguments, _ in sleeps) >= SHORTEST_BLOCKED_SECONDS


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()

    if waits_in_foreground(hook_event.get("tool_input", {})):
        event.deny(REASON)

    return 0
