from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator

from agent_hooks import chat_approval, event, locations, shell

SCRIPT_NAME = "release.py"
SCRIPT_PATH = os.path.join("watch-pr", "scripts", SCRIPT_NAME)
PYTHON = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")
PYTHON_OPTIONS_WITH_VALUES = {"-W", "-X", "-Q"}
PYTHON_CODE_OPTIONS = {"-c", "-m"}
SCRIPT_OPTIONS_WITH_VALUES = frozenset({"--interval", "--timeout"})
HTTP_CLIENTS = {"curl", "wget", "http", "https", "xh"}
APPROVE_SEGMENT = re.compile(r"(?:^|/)approve(?:[/?#]|$)", re.IGNORECASE)
CIRCLECI_APPROVE_URL = re.compile(r"circleci[^/\s]*/\S*?/approve(?:[/?#]|$)", re.IGNORECASE)
RELEASE_WORDS = re.compile(r"\b(?:release|deploy|ship|production)", re.IGNORECASE)
SHORT_SHA_LENGTH = 7
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n")
UNKNOWN = "an unknown "
DENIAL = (
    "Release to production only with the watch-pr skill's scripts/release.py, after the user says yes in chat; "
    "never call CircleCI approval endpoints or use the browser."
)
ALONE = "Run the release script on its own, not chained or piped with other commands, so the user's yes covers only the release."


def spellings(command: shell.SimpleCommand) -> Iterator[str]:
    for word in command.words[1:]:
        yield word
        expanded = shell.expand(word, command.variables)

        if expanded and expanded != word:
            yield expanded


def approves_directly(command: shell.SimpleCommand) -> bool:
    if command.name == "circleci":
        return "api" in command.words and any(APPROVE_SEGMENT.search(word) for word in spellings(command))

    return command.name in HTTP_CLIENTS and any(CIRCLECI_APPROVE_URL.search(word) for word in spellings(command))


def script_words(command: shell.SimpleCommand) -> list[str]:
    if os.path.basename(command.program) == SCRIPT_NAME:
        return [command.program, *command.words[1:]]

    if not PYTHON.match(command.name):
        return []

    remaining = command.words[1:]

    while remaining and remaining[0].startswith("-") and remaining[0] not in PYTHON_CODE_OPTIONS:
        option = remaining.pop(0)

        if option in PYTHON_OPTIONS_WITH_VALUES and remaining:
            remaining.pop(0)

    return remaining if remaining and os.path.basename(remaining[0]) == SCRIPT_NAME else []


def is_release_script(command: shell.SimpleCommand, path: str) -> bool:
    resolved = shell.resolve(command.directory, path, command.variables)

    return resolved is None or os.path.normpath(resolved).endswith(os.sep + SCRIPT_PATH)


def release_line(repository: str) -> str:
    path = locations.config_file("release")
    lines = path.read_text().splitlines() if path.is_file() else []

    for line in lines:
        fields = line.partition("#")[0].split()

        if fields and fields[0].lower() == repository.lower():
            approve = [field.partition("=")[2] for field in fields[2:] if field.startswith("approve=")]
            return approve[0] if approve else ""

    return ""


def release_target(words: list[str]) -> tuple[str, str]:
    operands = shell.parse_arguments(words[1:], SCRIPT_OPTIONS_WITH_VALUES).operands

    return (operands[0] if operands else UNKNOWN + "repository"), (operands[1] if len(operands) > 1 else UNKNOWN + "commit")


def ask_first(repository: str, commit: str) -> str:
    job = release_line(repository)
    request = "Ask the user in your reply whether to release " + repository + " " + commit

    if not job:
        missing = "no line for " + repository + " in " + str(locations.config_file("release")) + ", so the script will refuse."
        return request + " and run it only after they say yes in chat. There is " + missing

    return request + " (job " + job + ") and run it only after they say yes in chat."


def asks_about(repository: str, commit: str) -> Callable[[str], bool]:
    short_sha = commit[:SHORT_SHA_LENGTH].lower() if len(commit) >= SHORT_SHA_LENGTH else ""

    def is_release_question(sentence: str) -> bool:
        lowered = sentence.lower().strip().rstrip("*_`) ")
        names_release = repository.lower() in lowered or bool(short_sha and short_sha in lowered)

        return lowered.endswith("?") and bool(RELEASE_WORDS.search(lowered)) and names_release

    return lambda reply: any(is_release_question(sentence) for sentence in SENTENCE_BREAK.split(reply))


def named_words(repository: str, commit: str) -> frozenset[str]:
    return frozenset(chat_approval.WORD.findall((repository + " " + commit + " " + commit[:SHORT_SHA_LENGTH]).lower()))


def is_wrapper(command: shell.SimpleCommand) -> bool:
    return bool(shell.inline_script(command))


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command_line = str(hook_event.get("tool_input", {}).get("command", ""))
    commands = list(shell.nested_commands(command_line, hook_event.get("cwd") or None))

    if any(approves_directly(command) for command in commands):
        event.deny(DENIAL)
        return 0

    releases = [release_target(words) for command in commands for words in [script_words(command)] if words and is_release_script(command, words[0])]

    if not releases:
        return 0

    transcript = str(hook_event.get("transcript_path") or "")

    for repository, commit in releases:
        if not chat_approval.approved(transcript, asks_about(repository, commit), named_words(repository, commit)):
            event.deny(ask_first(repository, commit))
            return 0

    if len(releases) != len([command for command in commands if not is_wrapper(command)]):
        event.deny(ALONE)
        return 0

    event.decide("allow", "The user approved releasing " + " and ".join(repository + " " + commit for repository, commit in releases) + " in chat.")
    return 0
