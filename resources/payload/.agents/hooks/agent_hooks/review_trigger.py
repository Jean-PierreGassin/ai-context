from __future__ import annotations

import re
import unicodedata

from agent_hooks import event, locations, shell

REASON = "The comment is a configured review trigger."
ASK_REASON = "Posting a comment as the user needs their approval."
DEFAULT_TRIGGERS = ("@coderabbitai review", "@coderabbitai full review")
COMMAND = ["gh", "pr", "comment"]
PR_OPTIONS_WITH_VALUES = frozenset({"-R", "--repo"})
HERE_STRING = "<<<"
SUBSTITUTION = "$("
BACKTICK = "`"
LINE_BREAK = "\n"
BODY_OPTIONS = ("-b", "--body")
REPOSITORY_OPTIONS = ("-R", "--repo")
OPTIONS_WITH_VALUES = frozenset({*BODY_OPTIONS, *REPOSITORY_OPTIONS})
UNEXACT_CHARACTERS = frozenset("\\$`")
CONTROL = "Cc"
PULL_REQUEST = re.compile(r"\d+|https://[\w.-]+/[\w.-]+/[\w.-]+/pull/\d+")
REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+")


def ordered_triggers() -> list[str]:
    config = locations.config_file("review-triggers")

    if not config.is_file():
        return list(DEFAULT_TRIGGERS)

    lines = (line.strip() for line in config.read_text(encoding="utf-8").splitlines())

    return [line for line in lines if line and not line.startswith("#")]


def triggers() -> frozenset[str]:
    return frozenset(ordered_triggers())


def words(command: str) -> list[str] | None:
    if UNEXACT_CHARACTERS & set(command) or any(unicodedata.category(character) == CONTROL for character in command):
        return None

    found = list(shell.tokens(command))
    texts = [token.text for token in found if isinstance(token, shell.Word)]

    return texts if len(texts) == len(found) else None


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


def is_comment(command: shell.SimpleCommand) -> bool:
    if command.name != "gh" or command.words[1:2] != ["pr"]:
        return False

    return shell.parse_arguments(command.words[2:], PR_OPTIONS_WITH_VALUES).operands[:1] == ["comment"]


def heredoc_bodies(script: str) -> list[str]:
    return [heredoc.group(0).partition(LINE_BREAK)[2].rpartition(LINE_BREAK)[0] for heredoc in shell.HEREDOC.finditer(script)]


def inner_scripts(command: shell.SimpleCommand) -> list[str]:
    words = [command.program, *command.words[1:]]
    scripts = [word for word in words if SUBSTITUTION in word or LINE_BREAK in word]
    scripts += [words[index + 1] for index, word in enumerate(words[:-1]) if word == HERE_STRING]

    return scripts + ([" ".join(words[1:])] if command.name == "eval" else [])


def posts_comment(script: str) -> bool:
    text = script.replace(BACKTICK, LINE_BREAK)

    if any(posts_comment(body) for body in heredoc_bodies(text)):
        return True

    return any(is_comment(command) or any(map(posts_comment, inner_scripts(command))) for command in shell.nested_commands(text))


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    body = comment_body(command)

    if body is not None and body in triggers():
        event.decide("allow", REASON)
    elif posts_comment(command):
        event.decide("ask", ASK_REASON)

    return 0
