from __future__ import annotations

import os
import pathlib
import shlex
from collections.abc import Iterator

from agent_hooks import event, session_name, shell

GLOBAL_OPTIONS_WITH_VALUES = frozenset({"-S", "--server", "-C", "--client", "--timeout", "--color"})
NEW_OPTIONS_WITH_VALUES = frozenset({"-c", "--cwd", "--shell", "--env", "--window"})
REMOTE_OPTIONS = frozenset({"-S", "--server"})
HELPER = pathlib.Path(__file__).resolve().parents[2] / "skills" / "dispatch-session" / "scripts" / "agent-tab.py"


def new_session_arguments(words: list[str]) -> list[str] | None:
    global_options = shell.parse_arguments(words, GLOBAL_OPTIONS_WITH_VALUES, first_operand_ends_options=True)
    operands = global_options.operands

    if global_options.flags & REMOTE_OPTIONS:
        return None

    if operands[:1] == ["new"]:
        return operands[1:]

    return operands[2:] if operands[:2] == ["session", "new"] else None


def new_session_folder(command: shell.SimpleCommand) -> str | None:
    arguments = new_session_arguments(command.words[1:]) if command.name == "rex" else None

    if arguments is None:
        return None

    folder = shell.parse_arguments(arguments, NEW_OPTIONS_WITH_VALUES).value("-c", "--cwd")

    return shell.resolve(command.directory, folder, command.variables) if folder else command.directory


def new_session_folders(command: str, directory: str | None) -> Iterator[str]:
    for simple_command in shell.commands(command, directory):
        script = shell.inline_script(simple_command)

        if script:
            yield from new_session_folders(script, simple_command.directory)

        folder = new_session_folder(simple_command)

        if folder:
            yield folder


def reason(area: str) -> str:
    return "Open agents with `python3 " + shlex.quote(str(HELPER)) + " <dir> <label> -- <command>` so they share the " + area + " session."


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    directory = str(hook_event.get("cwd") or os.getcwd())
    areas = (session_name.area_for(folder) for folder in new_session_folders(command, directory))
    area = next((found for found in areas if found), "")

    if area:
        event.deny(reason(area))

    return 0
