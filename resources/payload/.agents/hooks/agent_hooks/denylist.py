from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass

from agent_hooks import locations

HOOK_NAME = "public-repo-guard"
LIST_NAME = "public-denylist"
SHOWN_HITS = 20
RETRY = "Remove each one (reword the commit, rename the file or edit the text), then retry."


@dataclass(frozen=True)
class Block:
    location: str
    text: str
    first_line: int = 0


@dataclass(frozen=True)
class Hit:
    location: str
    matched: str


class InvalidPatternError(Exception):
    def __init__(self, line_number: int) -> None:
        super().__init__("The " + LIST_NAME + " at " + str(list_path()) + " has an invalid pattern on line " + str(line_number) + ". Fix it, then retry.")


class UnreadableError(Exception):
    pass


def list_path() -> pathlib.Path:
    return locations.config_file(LIST_NAME)


def load() -> list[re.Pattern[str]]:
    patterns = []

    for line_number, line in enumerate(list_path().read_text(errors="replace").splitlines(), 1):
        source = line.strip()

        if not source or source.startswith("#"):
            continue

        try:
            patterns.append(re.compile(source, re.IGNORECASE | re.MULTILINE))
        except re.error:
            raise InvalidPatternError(line_number) from None

    return patterns


def location(block: Block, offset: int) -> str:
    if not block.first_line:
        return block.location

    return block.location + ":" + str(block.first_line + block.text.count("\n", 0, offset))


def block_hits(patterns: list[re.Pattern[str]], block: Block) -> list[Hit]:
    versions = (block.text, block.text.replace("\n", " "))
    matches = {
        (location(block, match.start()), match.group(0).replace("\n", " ")): None
        for version in versions
        for pattern in patterns
        for match in pattern.finditer(version)
        if match.group(0).strip()
    }

    return [Hit(place, matched) for place, matched in matches if not any(is_inside((place, matched), other) for other in matches)]


def is_inside(match: tuple[str, str], other: tuple[str, str]) -> bool:
    return match != other and match[0] == other[0] and match[1].lower() in other[1].lower()


def scan(patterns: list[re.Pattern[str]], blocks: list[Block]) -> list[Hit]:
    everything = "\n".join(block.text for block in blocks)
    joined = everything.replace("\n", " ")
    present = [pattern for pattern in patterns if pattern.search(everything) or pattern.search(joined)]

    return list(dict.fromkeys(hit for block in blocks if present for hit in block_hits(present, block)))


def report(places: str, hits: list[Hit]) -> str:
    listed = ["- " + hit.location + ' matches "' + hit.matched + '"' for hit in hits[:SHOWN_HITS]]
    hidden_count = len(hits) - len(listed)
    hidden = ["- and " + str(hidden_count) + " more"] if hidden_count else []

    return "\n".join(["This would publish terms from your " + LIST_NAME + " to " + places + ":", *listed, *hidden, RETRY])
