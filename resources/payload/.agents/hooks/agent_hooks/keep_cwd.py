from __future__ import annotations

import os
from collections.abc import Iterator

from agent_hooks import event, shell

RECURSIVE_FLAGS = {"-r", "-R", "--recursive"}
SCRIPT_RUNNERS = {"bash", "sh", "zsh"}
REMOVER_SCRIPTS = {"safe-remove.sh"}


def removed_operands(command: shell.SimpleCommand) -> tuple[str | None, list[str]]:
    words = command.words

    if command.name in SCRIPT_RUNNERS and len(words) > 1 and os.path.basename(words[1]) in REMOVER_SCRIPTS:
        return command.directory, words[2:]

    if command.name in REMOVER_SCRIPTS:
        return command.directory, words[1:]

    if command.name == "rm":
        arguments = shell.parse_arguments(words[1:])

        return command.directory, arguments.operands if arguments.flags & RECURSIVE_FLAGS else []

    if command.name != "git":
        return command.directory, []

    global_options, subcommand, subcommand_arguments = shell.git_invocation(words)

    if subcommand != "worktree" or subcommand_arguments[:1] != ["remove"]:
        return command.directory, []

    git_directory = global_options.value("-C")
    directory = shell.resolve(command.directory, git_directory, command.variables) if git_directory else command.directory

    return directory, shell.parse_arguments(subcommand_arguments[1:]).operands


def removed_directories(command_line: str, working_directory: str) -> Iterator[str]:
    for command in shell.commands(command_line, working_directory):
        directory, operands = removed_operands(command)

        for operand in operands:
            path = shell.resolve(directory, operand, command.variables)

            if path:
                parent, name = os.path.split(os.path.normpath(path))
                yield os.path.join(os.path.realpath(parent), name)


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    working_directory = str(hook_event.get("cwd") or os.getcwd())
    current = os.path.realpath(working_directory)

    for removed in removed_directories(command, working_directory):
        if current == removed or current.startswith(removed.rstrip(os.sep) + os.sep):
            event.deny(
                removed + " contains this session's working directory (" + working_directory + "), so removing it breaks every later command here. "
                "cd out of it in a separate command first, or leave the removal to another session."
            )
            return 0

    return 0
