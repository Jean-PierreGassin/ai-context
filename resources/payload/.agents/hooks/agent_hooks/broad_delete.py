from __future__ import annotations

import os
import re

from agent_hooks import event, shell

REASON = (
    "List the exact paths you created and delete those; a recursive delete with a glob or variable can remove other sessions' files. "
    'A variable written "${name:?}", or one set from mktemp earlier in the same command, is allowed.'
)
EXPANDING_CHARACTERS = set("*?[$`")
VARIABLE_REFERENCE = re.compile(r"\$\{(?P<guarded>\w+):\?[^}]*\}|\$\{?(?P<plain>\w+)\}?")
QUOTED_MKTEMP = re.compile(r"\w+=(?:\$\(\s*mktemp\b[^()`]*\)|`\s*mktemp\b[^`]*`)")
ASSIGNMENT_ONLY = re.compile(r"\w+=")
ASSIGNED_NAME = re.compile(r"(?<![\w$])(\w+)[+:]?=")
VARIABLE_USE = re.compile(r"\$\{?(\w+)")
NAME = re.compile(r"[A-Za-z_]\w*")
MKTEMP = "mktemp"
SUBSTITUTION_OPENER = "$("
SUBSTITUTION_DEPTH = {"$(": 1, "(": 1, ")": -1}
CREATED, TOUCHED, USED = "created", "touched", "used"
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
    arguments = shell.parse_arguments(shell.without_redirects(words[1:]))

    return arguments.operands if arguments.flags & shell.RECURSIVE_FLAGS else None


def find_targets(words: list[str]) -> list[str] | None:
    arguments = shell.without_redirects(words[1:])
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


def substitution_end(tokens: list[shell.Word | str], start: int) -> int:
    depth = 0

    for index in range(start, len(tokens)):
        depth += SUBSTITUTION_DEPTH.get(tokens[index], 0) if isinstance(tokens[index], str) else 0

        if depth == 0:
            return index

    return len(tokens)


def is_mktemp_assignment(tokens: list[shell.Word | str], index: int) -> bool:
    word = tokens[index]

    if word.quoted:
        return QUOTED_MKTEMP.fullmatch(word.text) is not None

    following = tokens[index + 1 :]
    program = following[1:2]

    if not ASSIGNMENT_ONLY.fullmatch(word.text) or following[:1] != [SUBSTITUTION_OPENER]:
        return False

    if not (program and isinstance(program[0], shell.Word) and program[0].text == MKTEMP):
        return False

    end = substitution_end(tokens, index + 1)

    return not any(isinstance(token, shell.Word) for token in tokens[end + 1 : end + 2])


def temporary_names(command: str) -> set[str]:
    tokens = list(shell.tokens(shell.without_heredocs(command)))
    events: dict[str, list[tuple[str, int]]] = {}

    for index, token in enumerate(tokens):
        if not isinstance(token, shell.Word):
            continue

        created = ASSIGNED_NAME.match(token.text).group(1) if is_mktemp_assignment(tokens, index) else ""

        if created:
            events.setdefault(created, []).append((CREATED, index))

        touched = {name for name in ASSIGNED_NAME.findall(token.text) if name != created}
        touched |= {token.text} if NAME.fullmatch(token.text) else set()

        for name in touched:
            events.setdefault(name, []).append((TOUCHED, index))

        for name in VARIABLE_USE.findall(token.text):
            events.setdefault(name, []).append((USED, index))

    return {name for name, found in events.items() if is_temporary(found)}


def is_temporary(events: list[tuple[str, int]]) -> bool:
    assignments = [(kind, index) for kind, index in events if kind != USED]

    if len(assignments) != 1 or assignments[0][0] != CREATED:
        return False

    return all(index > assignments[0][1] for kind, index in events if kind == USED)


def known_target(target: str, command: shell.SimpleCommand, temporary: set[str]) -> str:
    def substitute(reference: re.Match[str]) -> str:
        name = reference.group("guarded") or reference.group("plain")

        if name in temporary:
            return TEMPORARY

        if reference.group("guarded") is None:
            return "$"

        return command.variables.get(name) or UNKNOWN

    return VARIABLE_REFERENCE.sub(substitute, target)


def is_broad_target(target: str, command: shell.SimpleCommand, protected: set[str], session: str, temporary: set[str]) -> bool:
    known = known_target(target, command, temporary)

    if expands(known.replace(UNKNOWN, "")):
        return True

    if UNKNOWN in known or known.startswith(TEMPORARY):
        return PARENT in known.split(os.sep)

    path = shell.resolve(command.directory, known, {})

    return path is None or is_protected(os.path.realpath(path), protected, session)


def is_broad(command: shell.SimpleCommand, protected: set[str], session: str, temporary: set[str]) -> bool:
    targets = deleted_targets(command)

    if targets is None:
        return False

    return not targets or any(is_broad_target(target, command, protected, session, temporary) for target in targets)


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    working_directory = str(hook_event.get("cwd") or os.getcwd())
    protected = protected_directories(working_directory)
    session = str(hook_event.get("session_id") or "")
    temporary = temporary_names(command)
    simple_commands = shell.nested_commands(command, working_directory)

    if any(is_broad(simple_command, protected, session, temporary) for simple_command in simple_commands):
        event.deny(REASON)

    return 0
