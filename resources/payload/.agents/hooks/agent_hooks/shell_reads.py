from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

from agent_hooks import event, shell

HOOK_NAME = "shell-reads"
OPENING_TOOLS = {"Read", "Write"}
OPTIONS_WITH_VALUES = {
    "cat": frozenset(),
    "head": frozenset({"-n", "-c", "--lines", "--bytes"}),
    "tail": frozenset({"-n", "-c", "-s", "--lines", "--bytes", "--sleep-interval", "--pid"}),
    "sed": frozenset({"-e", "-f", "-l", "--expression", "--file", "--line-length"}),
    "nl": frozenset({"-b", "-d", "-f", "-h", "-i", "-l", "-n", "-s", "-v", "-w"}),
}
IN_PLACE_FLAGS = {"-i", "-I", "--in-place"}
SCRIPT_OPTIONS = {"-e", "-f", "--expression", "--file"}
DISCARDED_OUTPUTS = {"/dev/null", "1", "2", "-"}


class Record:
    def __init__(self, agent: str, kind: str) -> None:
        state_home = os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state"))
        self.path = os.path.join(state_home, "agents", HOOK_NAME, agent + "." + kind)

    def paths(self) -> set[str]:
        try:
            with open(self.path) as record:
                return set(record.read().splitlines())
        except OSError:
            return set()

    def add(self, paths: list[str]) -> None:
        if not os.path.exists(self.path):
            from agent_hooks import locations, state

            directory = locations.state_directory(HOOK_NAME)
            directory.mkdir(parents=True, exist_ok=True)
            state.forget_expired(directory)

        with open(self.path, "a") as record:
            record.write("".join(path + "\n" for path in paths))


def without_redirects(words: list[str]) -> list[str] | None:
    kept: list[str] = []
    remaining = iter(words)

    for word in remaining:
        if word not in shell.REDIRECTS:
            kept.append(word)
            continue

        target = next(remaining, "")

        if word not in ("<", "<<<") and target not in DISCARDED_OUTPUTS:
            return None

    return kept


def read_operands(command: shell.SimpleCommand) -> list[str]:
    words = without_redirects(command.words)

    if command.name not in OPTIONS_WITH_VALUES or words is None:
        return []

    arguments = shell.parse_arguments(words[1:], OPTIONS_WITH_VALUES[command.name])
    operands = [operand for operand in arguments.operands if operand not in ("-", shell.HEREDOC_WORD)]

    if command.name != "sed":
        return operands

    if arguments.flags & IN_PLACE_FLAGS:
        return []

    return operands if arguments.flags & SCRIPT_OPTIONS else operands[1:]


def read_files(command_line: str, working_directory: str) -> Iterator[str]:
    for command in shell.commands(command_line, working_directory):
        for operand in read_operands(command):
            path = shell.resolve(command.directory, operand, command.variables)

            if path and os.path.isfile(path):
                yield os.path.normpath(path)


def is_tracked(path: str) -> bool:
    import subprocess

    directory, name = os.path.split(path)
    completed = subprocess.run(["git", "-C", directory, "ls-files", "--error-unmatch", "--", name], capture_output=True, check=False)

    return completed.returncode == 0


def notes(hook_event: dict[str, Any]) -> list[str]:
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    working_directory = str(hook_event.get("cwd") or os.getcwd())
    agent = event.agent_name(hook_event)
    known = Record(agent, "opened").paths() | Record(agent, "noted").paths()
    candidates = {os.path.realpath(path): path for path in read_files(command, working_directory)}
    unread = {key: path for key, path in candidates.items() if key not in known and is_tracked(key)}

    if unread:
        Record(agent, "noted").add(list(unread))

    return ["To edit " + path + ", open it with Read first; a shell read doesn't count." for path in unread.values()]


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()

    if hook_event.get("tool_name") in OPENING_TOOLS:
        path = str(hook_event.get("tool_input", {}).get("file_path", ""))

        if path:
            Record(event.agent_name(hook_event), "opened").add([os.path.realpath(path)])

        return 0

    found = notes(hook_event)

    if found:
        event.add_context("PostToolUse", "\n".join(found))

    return 0
