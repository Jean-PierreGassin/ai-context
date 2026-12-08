from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass

HOOK_NAME = "public-repo-guard"
LIST_NAME = "public-denylist"
Text = tuple[str, str]


@dataclass(frozen=True)
class Hit:
    location: str
    matched: str


class InvalidPatternError(Exception):
    def __init__(self, line_number: int) -> None:
        super().__init__("line " + str(line_number))
        self.line_number = line_number


class UnreadableError(Exception):
    pass


def load(list_path: pathlib.Path) -> list[re.Pattern[str]]:
    patterns = []

    for line_number, line in enumerate(list_path.read_text(errors="replace").splitlines(), 1):
        source = line.strip()

        if not source or source.startswith("#"):
            continue

        try:
            patterns.append(re.compile(source, re.IGNORECASE | re.MULTILINE))
        except re.error:
            raise InvalidPatternError(line_number) from None

    return patterns


def lines(path: str, content: str) -> list[Text]:
    return [(path + ":" + str(number), line) for number, line in enumerate(content.splitlines(), 1)]


def scan(patterns: list[re.Pattern[str]], texts: list[Text]) -> list[Hit]:
    everything = "\n".join(text for _, text in texts)
    present = [pattern for pattern in patterns if pattern.search(everything)]
    hits: list[Hit] = []

    for location, text in texts if present else []:
        matches = list(dict.fromkeys(match.group(0) for pattern in present for match in pattern.finditer(text) if match.group(0)))
        hits += [Hit(location, matched) for matched in matches if not any(is_inside(matched, other) for other in matches)]

    return list(dict.fromkeys(hits))


def is_inside(matched: str, other: str) -> bool:
    return matched != other and matched.lower() in other.lower()
