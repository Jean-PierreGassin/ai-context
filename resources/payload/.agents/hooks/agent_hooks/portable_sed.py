from __future__ import annotations

import glob
import os
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from agent_hooks import event, shell

IN_PLACE_LETTERS = {"i", "I"}
VALUE_LETTERS = {"e", "f"}
FIND_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir"}
FIND_TERMINATORS = {";", "+"}
PROBE_SHELLS = {"bash", "zsh"}
PROBE_SECONDS = 10
PROBE = 'program="$1"; shift; for file in "$@"; do . "$file"; done >/dev/null 2>&1 </dev/null; "$program" --version 2>&1 </dev/null'
EXPLANATION = "The shell's sed is GNU sed, which reads the empty backup suffix after -i as a file name and has no -I"
CONTEXT = EXPLANATION + ", so the command ran as: "
REASON = EXPLANATION + ". Run instead: "
HEREDOC_REASON = EXPLANATION + ". Run the same command with -i and no empty suffix after it."


@dataclass(frozen=True)
class Edit:
    program: str
    start: int
    end: int
    replacement: str


def sed_starts(command: shell.SimpleCommand) -> Iterator[int]:
    if command.name == "sed":
        yield 0

    if command.name == "find":
        for index, word in enumerate(command.words[1:-1], 1):
            if word in FIND_ACTIONS and os.path.basename(command.words[index + 1]) == "sed":
                yield index + 1


def last_option_letter(word: str) -> str:
    if not word.startswith("-") or word.startswith("--"):
        return ""

    for position, letter in enumerate(word[1:], 2):
        if letter in VALUE_LETTERS or letter in IN_PLACE_LETTERS:
            return letter if position == len(word) else ""

    return ""


def empty_suffix(command: shell.SimpleCommand, start: int) -> tuple[int, int] | None:
    words = command.words
    index = start + 1

    while index < len(words) - 1:
        word = words[index]
        letter = last_option_letter(word)

        if word == "--" or (start > 0 and word in FIND_TERMINATORS):
            return None

        if letter in IN_PLACE_LETTERS and words[index + 1] == "" and command.quoted[index + 1]:
            return index, index + 1

        index += 2 if letter in VALUE_LETTERS else 1

    return None


def suffix_edits(command: str) -> Iterator[Edit]:
    for simple_command in shell.commands(command):
        for start in sed_starts(simple_command):
            found = empty_suffix(simple_command, start)
            program = simple_command.program if start == 0 else simple_command.words[start]
            expanded = shell.expand(program, simple_command.variables)

            if found is None or expanded is None:
                continue

            option, suffix = found
            replacement = simple_command.words[option][:-1] + "i"
            yield Edit(expanded, simple_command.spans[option][0], simple_command.spans[suffix][1], replacement)


def environment_files(session_id: str) -> list[str]:
    configuration = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    session_files = sorted(glob.glob(os.path.join(glob.escape(configuration), "session-env", session_id, "*.sh")))

    return [path for path in [os.environ.get("CLAUDE_ENV_FILE", ""), *session_files] if os.path.isfile(path)]


def probe_shell() -> str:
    login_shell = os.environ.get("SHELL", "")

    return login_shell if os.path.basename(login_shell) in PROBE_SHELLS else "bash"


def is_gnu(program: str, directory: str | None, files: list[str]) -> bool:
    try:
        result = subprocess.run(
            [probe_shell(), "-c", PROBE, "probe", program, *files],
            cwd=directory,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=PROBE_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return False

    return result.returncode == 0 and "GNU sed" in result.stdout


def gnu_edits(command: str, payload: dict[str, Any]) -> list[Edit]:
    edits = list(suffix_edits(command))

    if not edits:
        return []

    directory = payload.get("cwd")
    directory = directory if directory and os.path.isdir(directory) else None
    files = environment_files(event.session_name(payload))
    programs = {program: is_gnu(program, directory, files) for program in {edit.program for edit in edits}}

    return [edit for edit in edits if programs[edit.program]]


def rewrite(command: str, edits: list[Edit]) -> str:
    for edit in sorted(edits, key=lambda edit: edit.start, reverse=True):
        command = command[: edit.start] + edit.replacement + command[edit.end :]

    return command


def main(arguments: list[str]) -> int:
    payload = event.read_event()
    tool_input = payload.get("tool_input", {})
    command = tool_input.get("command", "")
    edits = gnu_edits(command, payload)

    if not edits:
        return 0

    heredoc = shell.HEREDOC.search(command)

    if heredoc and any(edit.end > heredoc.start() for edit in edits):
        event.deny(HEREDOC_REASON)
        return 0

    rewritten = rewrite(command, edits)

    if arguments[:1] == ["codex"]:
        event.deny(REASON + rewritten)
    else:
        event.update_input({**tool_input, "command": rewritten}, CONTEXT + rewritten)

    return 0
