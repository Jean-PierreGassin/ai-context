from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

from agent_hooks.reported_once import fingerprint
from agent_hooks.state import JsonStore

FINDING = re.compile(r"^- (?P<file>.*?):(?P<number>\d+) (?P<rule>.*)$")
STRICT_SECTION = "cannot be kept"
KEEP_SECTION = "keep it"
KEPT_HEADING = re.compile(r"^\W*kept findings\W*$", re.IGNORECASE)
HEADING = re.compile(r"^\s*(?:#|\*\*[^*]+\*\*:?\s*$)")
LISTED_LOCATION = re.compile(r"^\s*[-*]\s+`?(?P<location>[^\s`:]+:\d+)`?\W*(?P<reason>.*)$")
HOW_TO_KEEP = "list it under a Kept findings heading in your reply, one per line as `path:line`: why the rule does not apply"


@dataclass(frozen=True)
class Finding:
    file: str
    number: int
    rule: str
    is_strict: bool

    @property
    def location(self) -> str:
        return self.file + ":" + str(self.number)


def parse(failure: str) -> list[Finding]:
    findings = []
    section = ""

    for line in failure.splitlines():
        if not line.startswith("- "):
            section = "strict" if STRICT_SECTION in line else "keep" if KEEP_SECTION in line else ""
            continue

        match = FINDING.match(line)

        if section and match:
            findings.append(Finding(match["file"], int(match["number"]), match["rule"], section == "strict"))

    return findings


def strict_locations(failure: str) -> set[str]:
    return {finding.location for finding in parse(failure) if finding.is_strict}


def stripped_lines(root: str, file: str) -> list[str]:
    try:
        with open(os.path.join(root, file), errors="replace") as source:
            return [line.strip() for line in source.read().splitlines()]
    except OSError:
        return []


def line_text(root: str, file: str, number: int) -> str:
    lines = stripped_lines(root, file)

    return lines[number - 1] if 0 < number <= len(lines) else ""


def still_present(findings: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    present = {}

    for entry_key, entry in findings.items():
        lines = stripped_lines(entry["root"], entry["file"])

        if entry["text"] not in lines:
            continue

        _, _, stored_number = entry["location"].rpartition(":")
        is_in_place = stored_number.isdigit() and 0 < int(stored_number) <= len(lines) and lines[int(stored_number) - 1] == entry["text"]
        present[entry_key] = entry if is_in_place else {**entry, "location": entry["file"] + ":" + str(lines.index(entry["text"]) + 1)}

    return present


def key(root: str, file: str, rule: str, text: str) -> str:
    return fingerprint("\0".join([root, file, rule, text]))


def store(session: str) -> JsonStore:
    return JsonStore("verify-changes", session + "-kept-findings")


def remember(session: str, root: str, failures: list[str]) -> None:
    findings = [finding for failure in failures for finding in parse(failure)]

    if not findings:
        return

    def add(stored: dict[str, Any]) -> None:
        recorded = stored.setdefault("findings", {})

        for finding in findings:
            text = line_text(root, finding.file, finding.number)
            entry = {"root": root, "file": finding.file, "location": finding.location, "rule": finding.rule, "text": text, "strict": finding.is_strict}
            recorded.setdefault(key(root, finding.file, finding.rule, text), entry)

    store(session).update(add)


def listed(message: str) -> dict[str, str]:
    reasons = {}
    is_listing = False

    for line in message.splitlines():
        if KEPT_HEADING.match(line):
            is_listing = True
            continue

        if HEADING.match(line):
            is_listing = False
            continue

        location = LISTED_LOCATION.match(line) if is_listing else None

        if location and location["reason"].strip() and not cites_existing_code(location["reason"]):
            reasons[location["location"]] = location["reason"].strip()

    return reasons


def cites_existing_code(reason: str) -> bool:
    existing_code = (
        r"\bhouse (?:pattern|style|convention)"
        r"|\bexisting (?:code|pattern|style|convention)"
        r"|\b(?:codebase|repo(?:sitory)?)(?:'s)? (?:pattern|style|convention)"
        r"|\b(?:matches|follows|mirrors|same as|consistent with) (?:the )?(?:existing|surrounding|nearby|neighbouring|neighboring|other|sibling)\b"
    )

    return bool(re.search(existing_code, reason, re.IGNORECASE))


def names_location(listed_location: str, location: str) -> bool:
    return location == listed_location or location.endswith("/" + listed_location)


def listed_reason(reasons: dict[str, str], location: str) -> str:
    matches = [reason for listed_location, reason in reasons.items() if names_location(listed_location, location)]

    return matches[0] if matches else ""


def with_copies(entry: dict[str, Any], finding: Finding, copies: int) -> dict[str, Any]:
    current = {**entry, "location": finding.location, "strict": finding.is_strict, "copies": copies}

    if copies > entry.get("kept_copies", 1):
        current.pop("reason", None)

    return current


def with_reasons(findings: dict[str, dict[str, Any]], reasons: dict[str, str]) -> dict[str, dict[str, Any]]:
    for entry in findings.values():
        reason = listed_reason(reasons, entry["location"])

        if reason and not entry["strict"]:
            entry.update(reason=reason, kept_copies=entry.get("copies", 1))

    return findings


def strict_report(findings: list[dict[str, Any]]) -> str:
    return "These style findings break rules that cannot be kept. Fix each:\n- " + "\n- ".join(entry["location"] + " " + entry["rule"] for entry in findings)


def handoff_report(findings: list[dict[str, Any]]) -> str:
    return (
        "Your reply hands off the work while these style findings are still in the code. Fix each, or "
        + HOW_TO_KEEP
        + ". Existing code or a house pattern is not a reason: the user's rules beat existing code"
        + ":\n- "
        + "\n- ".join(entry["location"] + " " + entry["rule"] for entry in findings)
    )
