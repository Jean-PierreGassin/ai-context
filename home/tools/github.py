import itertools
import re

from changes import output_of, repository
from shell import Command


def value_of(words: list[str], *options: str) -> str:
    short = len("-X")

    for word, after in itertools.pairwise([*(re.sub(r"^-i(?=\w)", "-", word) for word in words), ""]):
        name, _, value = word.partition("=")

        if word in options:
            return after

        if name in options:
            return value

        if word[:short] in options and not word.startswith("--"):
            return word[short:]

    return ""


def plain_words(command: Command) -> list[str]:
    short = {"-A", "-B", "-F", "-H", "-R", "-X", "-b", "-c", "-f", "-q", "-t"}
    about_text = {"--author-email", "--body", "--body-file", "--comment", "--subject", "--title"}
    about_place = {"--base", "--head", "--match-head-commit", "--repo"}
    about_request = {"--field", "--header", "--input", "--jq", "--method", "--raw-field"}
    takes_value = short | about_text | about_place | about_request
    pairs = itertools.pairwise(command.words)

    return [word for before, word in pairs if not word.startswith("-") and before not in takes_value]


def action_of(command: Command) -> str:
    noun, verb = [*plain_words(command), "", ""][:2]

    return f"{noun} {verb}".strip() if command.name == "gh" else ""


def target_repository(command: Command) -> str:
    address = r"(?:https://github\.com/|/?repos/)([\w.-]+/[\w.-]+)"
    named = [match[1] for word in plain_words(command)[1:] if (match := re.match(address, word))]

    return (value_of(command.words, "-R", "--repo") or next(iter(named), repository(command.directory))).lower()


def writes_through_api(words: list[str]) -> bool:
    is_write = bool(value_of(words, "-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"))

    return is_write and value_of(words, "-X", "--method").upper() != "GET"


def is_bot_request(text: str) -> bool:
    asked = re.fullmatch(r"@([\w-]+) (full )?review", text)

    return bool(asked) and output_of(["gh", "api", f"users/{asked[1]}", "--jq", ".type"]) in ("Bot", "Organization")
