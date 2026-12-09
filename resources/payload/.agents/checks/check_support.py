from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from types import ModuleType

CHECKS_DIRECTORY = Path(__file__).resolve().parent
MAXIMUM_REPORTED_FINDINGS = 15
NOT_NEWLINE = re.compile(r"[^\n]")


def added_line_numbers() -> dict[str, set[int]]:
    numbers: dict[str, set[int]] = defaultdict(set)
    listing_path = os.environ.get("ADDED_LINES", "")

    if not listing_path:
        return numbers

    with open(listing_path) as listing:
        for entry in listing.read().splitlines():
            path, _, number = entry.rpartition(":")

            if path and number.isdigit():
                numbers[path].add(int(number))

    return numbers


def blanked(text: str) -> str:
    return NOT_NEWLINE.sub(" ", text)


def blank(match: re.Match[str]) -> str:
    return blanked(match.group(0))


def matching_close(code: str, opening: int, open_character: str, close_character: str) -> int:
    depth = 0

    for position in range(opening, len(code)):
        depth += (code[position] == open_character) - (code[position] == close_character)

        if depth == 0:
            return position

    return -1


def is_tracked(path: str) -> bool:
    directory, name = os.path.split(os.path.abspath(path))

    try:
        listing = subprocess.run(["git", "-C", directory, "ls-files", "--error-unmatch", "--", name], capture_output=True, check=False)
    except OSError:
        return True

    return listing.returncode == 0


def is_new_file(path: str, lines: list[str], numbers: set[int]) -> bool:
    is_whole_file_added = bool(lines) and all(number in numbers for number, line in enumerate(lines, start=1) if line.strip())

    return is_whole_file_added and not is_tracked(path)


def load_module(name: str, path: Path) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]

    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    sys.modules[name] = module
    specification.loader.exec_module(module)

    return module


def load_check(name: str) -> ModuleType:
    return load_module(name.replace("-", "_"), CHECKS_DIRECTORY / f"{name}.py")


def report(findings: list[str]) -> int:
    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:MAXIMUM_REPORTED_FINDINGS]))

    return 1 if findings else 0
