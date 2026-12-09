from __future__ import annotations

import os
import re

from agent_hooks import event, shell

REASON = (
    "List the exact paths you created and delete those; a recursive delete with a glob or variable can remove other sessions' files. "
    'To delete a folder held in a variable, write it as "${name:?}".'
)
EXPANDING_CHARACTERS = set("*?[$`")
GUARDED_VARIABLE = re.compile(r"\$\{(\w+):\?[^}]*\}")
UNKNOWN = "\0"
PARENT = ".."
FIND_DELETES = {"-delete"}
FIND_EXPRESSION_START = ("-", "(", "!")
SCRATCH_NAMES = {"scratchpad"}
COLLECTION_NAMES = {"worktrees"}


def expands(word: str) -> bool:
    return bool(EXPANDING_CHARACTERS & set(word))


def rm_targets(command: shell.SimpleCommand) -> list[str] | None:
    arguments = shell.parse_arguments(shell.without_redirects(command)[1:])

    return arguments.operands if arguments.flags & shell.RECURSIVE_FLAGS else None


def find_targets(command: shell.SimpleCommand) -> list[str] | None:
    arguments = shell.without_redirects(command)[1:]
    starts = []

    while arguments and not arguments[0].startswith(FIND_EXPRESSION_START):
        starts.append(arguments.pop(0))

    executes_rm = any(word in ("-exec", "-execdir") and following == "rm" for word, following in zip(arguments, arguments[1:]))

    if not FIND_DELETES & set(arguments) and not executes_rm:
        return None

    return (starts or ["."]) + [word for word in arguments if expands(word)]


def deleted_targets(command: shell.SimpleCommand) -> list[str] | None:
    if command.name == "rm":
        return rm_targets(command)

    if command.name == "find":
        return find_targets(command)

    return None


def repository_root(directory: str) -> str:
    current = os.path.realpath(directory)

    while not os.path.exists(os.path.join(current, ".git")):
        parent = os.path.dirname(current)

        if parent == current:
            return ""

        current = parent

    return current


def protected_directories(working_directory: str) -> set[str]:
    shared = {os.path.expanduser("~"), os.environ.get("TMPDIR", "/tmp"), "/tmp", "/var/tmp", repository_root(working_directory)}

    return {os.path.realpath(directory) for directory in shared if directory}


def is_protected(path: str, protected: set[str], session: str) -> bool:
    name = os.path.basename(path)
    is_ancestor = any(directory == path or directory.startswith(path.rstrip(os.sep) + os.sep) for directory in protected)

    return is_ancestor or name in SCRATCH_NAMES or name in COLLECTION_NAMES or name == session


def known_target(target: str, command: shell.SimpleCommand) -> str:
    return GUARDED_VARIABLE.sub(lambda reference: command.variables.get(reference.group(1)) or UNKNOWN, target)


def is_broad_target(target: str, command: shell.SimpleCommand, protected: set[str], session: str) -> bool:
    known = known_target(target, command)

    if expands(known.replace(UNKNOWN, "")):
        return True

    if UNKNOWN in known:
        return PARENT in known.split(os.sep)

    path = shell.resolve(command.directory, known, {})

    return path is None or is_protected(os.path.realpath(path), protected, session)


def is_broad(command: shell.SimpleCommand, protected: set[str], session: str) -> bool:
    targets = deleted_targets(command)

    if targets is None:
        return False

    return not targets or any(is_broad_target(target, command, protected, session) for target in targets)


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    working_directory = str(hook_event.get("cwd") or os.getcwd())
    protected = protected_directories(working_directory)
    session = str(hook_event.get("session_id") or "")
    simple_commands = shell.nested_commands(command, working_directory)

    if any(is_broad(simple_command, protected, session) for simple_command in simple_commands):
        event.deny(REASON)

    return 0
