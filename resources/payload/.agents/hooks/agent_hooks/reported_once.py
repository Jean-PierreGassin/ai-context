from __future__ import annotations

import functools
import hashlib
import os
import re
from typing import Any

from agent_hooks.state import JsonStore

LOCATION = re.compile(r"([^\s:'\"()\[\]]+):(\d+)")
COUNT = re.compile(r"(?<![\w.:#/-])\d+(?!\.?\w)")
ORDINAL_NOUN = re.compile(r"\b(?:parameter|argument|arg|item|element|entry|step|column|position|index)\s+$", re.IGNORECASE)


class ReportedOnce:
    def __init__(self, hook_name: str, session: str) -> None:
        self.store = JsonStore(hook_name, session + "-reported")

    def keep_new(self, reports: list[str], limit: int | None = None) -> list[str]:
        def take_new(stored: dict[str, Any]) -> list[str]:
            new_reports = [report for report in dict.fromkeys(reports) if fingerprint(report) not in stored]
            kept = new_reports[:limit]
            stored.update({fingerprint(report): True for report in kept})
            hidden_count = len(new_reports) - len(kept)

            if not hidden_count:
                return kept

            return kept + ["and " + str(hidden_count) + " more like these"]

        return self.store.update(take_new)

    def keep_new_findings(self, failures: list[str], roots: list[str]) -> list[str]:
        def take_new(stored: dict[str, Any]) -> list[str]:
            new_failures = [take_new_finding(stored, failure, roots) for failure in dict.fromkeys(failures)]

            return [failure for failure in new_failures if failure]

        return self.store.update(take_new)

    def unreported(self, reports: list[str]) -> list[str]:
        stored = self.store.load()

        return [report for report in reports if fingerprint(report) not in stored]

    def is_first(self, report_key: str) -> bool:
        return bool(self.keep_new([report_key], 1))


def fingerprint(report: str) -> str:
    return hashlib.sha256(report.encode()).hexdigest()[:16]


def take_new_finding(stored: dict[str, Any], failure: str, roots: list[str]) -> str:
    lines = failure.splitlines()
    keys = [fingerprint(key) if key else "" for key in (finding_key(line, roots) for line in lines)]
    candidate_keys = [key for key in keys if key] or [fingerprint(failure)]
    new_keys = [key for key in candidate_keys if key not in stored]

    if not new_keys:
        return ""

    stored.update(dict.fromkeys(new_keys, True))

    return "\n".join(line for line, key in zip(lines, keys) if not key or key in new_keys)


@functools.cache
def file_lines(path: str) -> list[str]:
    try:
        with open(path, errors="replace") as source:
            return source.read().splitlines()
    except OSError:
        return []


def line_text(path: str, number: int, roots: list[str]) -> str | None:
    for root in roots:
        lines = file_lines(os.path.join(root, path))

        if 0 < number <= len(lines):
            return lines[number - 1].strip()

    return None


def finding_key(line: str, roots: list[str]) -> str:
    is_located = False
    parts = []
    end = 0

    for location in LOCATION.finditer(line):
        text = line_text(location.group(1), int(location.group(2)), roots)
        is_located = is_located or text is not None
        parts += [without_counts(line[end : location.start()]), location.group(0) if text is None else location.group(1) + ":" + text]
        end = location.end()

    parts.append(without_counts(line[end:]))

    return "".join(parts) if is_located else ""


def without_counts(text: str) -> str:
    return COUNT.sub(lambda number: number.group(0) if ORDINAL_NOUN.search(text, 0, number.start()) else "#", text)
