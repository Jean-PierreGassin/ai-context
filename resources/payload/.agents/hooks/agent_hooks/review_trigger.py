from __future__ import annotations

import re

from agent_hooks import event, locations, shell

REASON = "The comment is a configured review trigger."
DEFAULT_TRIGGERS = frozenset({"@coderabbitai review", "@coderabbitai full review"})
COMMAND = ["gh", "pr", "comment"]
BODY_OPTIONS = ("-b", "--body")
REPOSITORY_OPTIONS = ("-R", "--repo")
OPTIONS_WITH_VALUES = frozenset({*BODY_OPTIONS, *REPOSITORY_OPTIONS})
UNEXACT_CHARACTERS = frozenset("\\$`")
PULL_REQUEST = re.compile(r"\d+|https://[\w.-]+/[\w.-]+/[\w.-]+/pull/\d+")
REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+")


def triggers() -> frozenset[str]:
    config = locations.config_file("review-triggers")

    if not config.is_file():
        return DEFAULT_TRIGGERS

    lines = (line.strip() for line in config.read_text(encoding="utf-8").splitlines())

    return frozenset(line for line in lines if line and not line.startswith("#"))


def words(command: str) -> list[str] | None:
    if UNEXACT_CHARACTERS & set(command):
        return None

    found = list(shell.tokens(command))

    return [token.text for token in found] if all(isinstance(token, shell.Word) for token in found) else None


def comment_body(command: str) -> str | None:
    texts = words(command)

    if texts is None or texts[: len(COMMAND)] != COMMAND:
        return None

    arguments = shell.parse_arguments(texts[len(COMMAND) :], OPTIONS_WITH_VALUES)
    bodies = [body for option in BODY_OPTIONS for body in arguments.values.get(option, [])]
    repositories = [named for option in REPOSITORY_OPTIONS for named in arguments.values.get(option, [])]
    names_repository = bool(arguments.flags & set(REPOSITORY_OPTIONS))

    if not arguments.flags <= OPTIONS_WITH_VALUES or len(bodies) != 1 or len(arguments.operands) > 1:
        return None

    if names_repository and (len(repositories) != 1 or not REPOSITORY.fullmatch(repositories[0])):
        return None

    if arguments.operands and not PULL_REQUEST.fullmatch(arguments.operands[0]):
        return None

    return bodies[0]


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    body = comment_body(str(hook_event.get("tool_input", {}).get("command", "")))

    if body is not None and body in triggers():
        event.decide("allow", REASON)

    return 0
