from __future__ import annotations

import itertools
import re

from changes import repository
from shell import Command


def value_of(words: list[str], *options: str) -> str:
    short = len("-X")

    for word, after in itertools.pairwise([*words, ""]):
        name, _, value = word.partition("=")

        if word in options:
            return after

        if name in options:
            return value

        if word[:short] in options and not word.startswith("--"):
            return word[short:]

    return ""


def action_of(command: Command) -> str:
    pairs = itertools.pairwise(command.words)
    noun_and_verb = [word for before, word in pairs if not word.startswith("-") and before not in ("-R", "--repo")][:2]

    return " ".join(noun_and_verb) if command.name == "gh" else ""


def target_repository(command: Command) -> str:
    linked = re.search(r"github\.com/([\w.-]+/[\w.-]+)/pull/", " ".join(command.words))

    return (value_of(command.words, "-R", "--repo") or (linked[1] if linked else repository(command.directory))).lower()
