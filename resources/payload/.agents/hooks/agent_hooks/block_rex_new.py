from __future__ import annotations

import os
import pathlib
import shlex
from collections.abc import Iterator

from agent_hooks import event, session_name, shell

GLOBAL_OPTIONS_WITH_VALUES = frozenset({"-S", "--server", "-C", "--client", "--timeout", "--color"})
NEW_OPTIONS_WITH_VALUES = frozenset({"-c", "--cwd", "--shell", "--env", "--window"})
SERVER_OPTION = "-S"
LONG_SERVER_OPTION = "--server"
AGENTS = frozenset({"claude", "codex"})
HELPER = pathlib.Path(__file__).resolve().parents[2] / "skills" / "dispatch-session" / "scripts" / "agent-tab.py"


def before_command(words: list[str]) -> list[str]:
    return words[: words.index("--")] if "--" in words else words


def names_server(words: list[str]) -> bool:
    return any(word.startswith(SERVER_OPTION) or word.split("=", 1)[0] == LONG_SERVER_OPTION for word in before_command(words))


def new_session_arguments(words: list[str]) -> list[str] | None:
    operands = shell.parse_arguments(words, GLOBAL_OPTIONS_WITH_VALUES, first_operand_ends_options=True).operands

    if names_server(words):
        return None

    if operands[:1] == ["new"]:
        return operands[1:]

    return operands[2:] if operands[:2] == ["session", "new"] else None


def launches_agent(arguments: list[str]) -> bool:
    if "--" not in arguments:
        return False

    command = shlex.join(arguments[arguments.index("--") + 1 :])

    return any(simple_command.name in AGENTS for simple_command in shell.nested_commands(command))


def agent_folder(command: shell.SimpleCommand) -> str | None:
    arguments = new_session_arguments(command.words[1:]) if command.name == "rex" else None

    if arguments is None or not launches_agent(arguments):
        return None

    folder = shell.parse_arguments(before_command(arguments), NEW_OPTIONS_WITH_VALUES).value("-c", "--cwd")
    resolved = shell.resolve(command.directory, folder, command.variables) if folder else None

    return resolved or command.directory


def agent_folders(command: str, directory: str) -> Iterator[str]:
    for simple_command in shell.nested_commands(command, directory):
        folder = agent_folder(simple_command)

        if folder:
            yield folder


def reason(area: str) -> str:
    return (
        "An agent started with `rex new` gets a session of its own. Open it with `python3 "
        + shlex.quote(str(HELPER))
        + " <dir> <label> -- <agent command>` so agents share the "
        + area
        + " session."
    )


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    directory = str(hook_event.get("cwd") or os.getcwd())
    area = next((found for found in map(session_name.area_for, agent_folders(command, directory)) if found), "")

    if area:
        event.deny(reason(area))

    return 0
