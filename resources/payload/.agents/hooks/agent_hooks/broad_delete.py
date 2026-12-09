from __future__ import annotations

import os
import re

from agent_hooks import event, shell

REASON = (
    "List the exact paths you created and delete those; a recursive delete with a glob or variable can remove other sessions' files. "
    'A variable written "${name:?}", or one set from mktemp earlier in the same command, is allowed.'
)
RECURSIVE_FLAGS = {"-r", "-R", "--recursive"}
EXPANDING_CHARACTERS = set("*?[$`")
VARIABLE_REFERENCE = re.compile(r"\$\{(?P<guarded>\w+):\?[^}]*\}|\$\{?(?P<plain>\w+)\}?")
MKTEMP_ASSIGNMENT = re.compile(r"(?P<name>\w+)=(?P<quote>[\"']?)(?P<opener>\$\(|`)\s*mktemp\b")
PARENTHESIS_DEPTH = {"(": 1, ")": -1}
TEMPORARY = "/dev/null/mktemp"
UNKNOWN = "\0"
PARENT = ".."
FIND_DELETES = {"-delete"}
FIND_EXPRESSION_START = ("-", "(", "!")
SCRATCH_NAMES = {"scratchpad"}
COLLECTION_NAMES = {"worktrees"}


def expands(word: str) -> bool:
    return bool(EXPANDING_CHARACTERS & set(word))


def rm_targets(words: list[str]) -> list[str] | None:
    arguments = shell.parse_arguments(words[1:])

    return arguments.operands if arguments.flags & RECURSIVE_FLAGS else None


def find_targets(words: list[str]) -> list[str] | None:
    arguments = words[1:]
    starts = []

    while arguments and not arguments[0].startswith(FIND_EXPRESSION_START):
        starts.append(arguments.pop(0))

    executes_rm = any(word in ("-exec", "-execdir") and following == "rm" for word, following in zip(arguments, arguments[1:]))

    if not FIND_DELETES & set(arguments) and not executes_rm:
        return None

    return (starts or ["."]) + [word for word in arguments if expands(word)]


def deleted_targets(command: shell.SimpleCommand) -> list[str] | None:
    if command.name == "rm":
        return rm_targets(command.words)

    if command.name == "find":
        return find_targets(command.words)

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


def substitution_end(command: str, start: int, opener: str) -> int:
    if opener == "`":
        closing = command.find("`", start)

        return len(command) if closing < 0 else closing + 1

    depth = 1

    for index in range(start, len(command)):
        depth += PARENTHESIS_DEPTH.get(command[index], 0)

        if depth == 0:
            return index + 1

    return len(command)


def with_temporary_paths(command: str) -> str:
    parts = []
    position = 0

    for assignment in MKTEMP_ASSIGNMENT.finditer(command):
        if assignment.start() < position:
            continue

        end = substitution_end(command, assignment.end(), assignment.group("opener"))

        if assignment.group("quote") and command[end : end + 1] == assignment.group("quote"):
            end += 1

        parts += [command[position : assignment.start()], assignment.group("name") + "=" + TEMPORARY]
        position = end

    return "".join(parts) + command[position:]


def known_target(target: str, command: shell.SimpleCommand) -> str:
    def substitute(reference: re.Match[str]) -> str:
        value = command.variables.get(reference.group("guarded") or reference.group("plain"), "")

        if value.startswith(TEMPORARY):
            return value

        if reference.group("guarded") is None:
            return "$"

        return value or UNKNOWN

    return VARIABLE_REFERENCE.sub(substitute, target)


def is_broad_target(target: str, command: shell.SimpleCommand, protected: set[str], session: str) -> bool:
    known = known_target(target, command)

    if expands(known.replace(UNKNOWN, "")):
        return True

    if UNKNOWN in known or known.startswith(TEMPORARY):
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
    command = with_temporary_paths(str(hook_event.get("tool_input", {}).get("command", "")))
    working_directory = str(hook_event.get("cwd") or os.getcwd())
    protected = protected_directories(working_directory)
    session = str(hook_event.get("session_id") or "")
    simple_commands = shell.nested_commands(command, working_directory)

    if any(is_broad(simple_command, protected, session) for simple_command in simple_commands):
        event.deny(REASON)

    return 0
