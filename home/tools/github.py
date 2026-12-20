import itertools
import re

from changes import output_of, repository
from shell import Command


def option_value(word: str, after: str, options: tuple[str, ...]) -> str | None:
    short = len("-X")
    name, _, value = word.partition("=")

    if word in options:
        return after

    if name in options:
        return value

    return word[short:] if word[:short] in options and not word.startswith("--") else None


def value_of(words: list[str], *options: str) -> str:
    pairs = itertools.pairwise([*(re.sub(r"^-i(?=\w)", "-", word) for word in words), ""])

    return next((found for word, after in pairs if (found := option_value(word, after, options)) is not None), "")


def plain_words(command: Command) -> list[str]:
    takes_value = re.compile(
        r"-[ABFHRXbcfqt]|--(author-email|body|body-file|comment|subject|title|base|head|match-head-commit|repo"
        r"|field|header|input|jq|method|raw-field)"
    )
    pairs = itertools.pairwise(command.words)

    return [word for before, word in pairs if not word.startswith("-") and not takes_value.fullmatch(before)]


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
