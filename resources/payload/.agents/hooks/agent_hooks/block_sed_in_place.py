from __future__ import annotations

import os

from agent_hooks import event, shell

REASON = "Change files with Edit or Write, not `sed -i`."
IN_PLACE_LETTERS = {"i", "I"}
VALUE_LETTERS = {"e", "f"}
LONG_OPTIONS_WITH_VALUES = {"--expression", "--file"}
FIND_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir"}
FIND_TERMINATORS = {";", "+"}
SHELLS = {"sh", "bash", "zsh", "dash"}


def sed_arguments(command: shell.SimpleCommand) -> list[list[str]]:
    if command.name == "sed":
        return [command.words[1:]]

    if command.name != "find":
        return []

    return [command.words[index + 2 :] for index, word in enumerate(command.words[:-1]) if word in FIND_ACTIONS and os.path.basename(command.words[index + 1]) == "sed"]


def short_option_effect(word: str) -> tuple[str, bool]:
    for position, letter in enumerate(word[1:], 2):
        if letter in IN_PLACE_LETTERS or letter in VALUE_LETTERS:
            return letter, position == len(word)

    return "", False


def edits_in_place(arguments: list[str]) -> bool:
    remaining = list(arguments)

    while remaining:
        word = remaining.pop(0)

        if word == "--" or word in FIND_TERMINATORS:
            return False

        if word == "--in-place" or word.startswith("--in-place="):
            return True

        if word in LONG_OPTIONS_WITH_VALUES and remaining:
            remaining.pop(0)
            continue

        if not word.startswith("-") or word.startswith("--"):
            continue

        letter, is_last = short_option_effect(word)

        if letter in IN_PLACE_LETTERS:
            return True

        if letter in VALUE_LETTERS and is_last and remaining:
            remaining.pop(0)

    return False


def shell_script(command: shell.SimpleCommand) -> str:
    if command.name not in SHELLS:
        return ""

    for index, word in enumerate(command.words[1:-1], 1):
        if not word.startswith("-"):
            return ""

        if "c" in word[1:]:
            return command.words[index + 1]

    return ""


def has_in_place_sed(command: str) -> bool:
    for simple_command in shell.commands(command):
        script = shell_script(simple_command)

        if any(edits_in_place(sed_words) for sed_words in sed_arguments(simple_command)) or (script and has_in_place_sed(script)):
            return True

    return False


def main(arguments: list[str]) -> int:
    if has_in_place_sed(event.read_event().get("tool_input", {}).get("command", "")):
        event.deny(REASON)

    return 0
