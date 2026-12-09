from __future__ import annotations

import os
import re
from collections.abc import Iterator
from typing import Any

from agent_hooks import event, locations, shell

HOOK_NAME = "shell-reads"
NOT_READ_ERROR = re.compile(r"has not been read yet", re.IGNORECASE)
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
OUTPUT_REDIRECTS = shell.REDIRECTS - {"<", "<<<", "<&"}


class Record:
    def __init__(self, agent: str, kind: str) -> None:
        self.directory = locations.state_directory(HOOK_NAME)
        self.path = self.directory / (agent + "." + kind)

    def paths(self) -> set[str]:
        try:
            with open(self.path) as record:
                return set(record.read().splitlines())
        except OSError:
            return set()

    def add(self, paths: list[str]) -> None:
        if not self.path.exists():
            from agent_hooks import state

            self.directory.mkdir(parents=True, exist_ok=True)
            state.forget_expired(self.directory)

        with open(self.path, "a") as record:
            record.write("".join(path + "\n" for path in paths))


def writes_output_to_file(command: shell.SimpleCommand) -> bool:
    return any(operator in OUTPUT_REDIRECTS and target not in DISCARDED_OUTPUTS for operator, target in shell.redirects(command))


def read_operands(command: shell.SimpleCommand) -> list[str]:
    if command.name not in OPTIONS_WITH_VALUES or writes_output_to_file(command):
        return []

    words = shell.without_redirects(command)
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


def record_shell_reads(hook_event: dict[str, Any]) -> None:
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    working_directory = str(hook_event.get("cwd") or os.getcwd())
    record = Record(event.agent_name(hook_event), "read")
    known = record.paths()
    read = sorted({os.path.realpath(path) for path in read_files(command, working_directory)} - known)
    tracked = [path for path in read if is_tracked(path)]

    if tracked:
        record.add(tracked)


def failed_edit_hint(hook_event: dict[str, Any]) -> str:
    if not NOT_READ_ERROR.search(str(hook_event.get("error", ""))):
        return ""

    path = str(hook_event.get("tool_input", {}).get("file_path", ""))
    key = os.path.realpath(path) if path else ""
    agent = event.agent_name(hook_event)

    if not key or key not in Record(agent, "read").paths() or key in Record(agent, "hinted").paths():
        return ""

    Record(agent, "hinted").add([key])

    return "You read " + path + " in the shell, which does not count as opening it: open it with Read, then edit it."


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()

    if hook_event.get("hook_event_name") == "PostToolUseFailure":
        hint = failed_edit_hint(hook_event)

        if hint:
            event.add_context("PostToolUseFailure", hint)

        return 0

    if hook_event.get("tool_name") == "Bash":
        record_shell_reads(hook_event)

    return 0
