from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from agent_hooks import locations, patterns, repository
from agent_hooks.reported_once import ReportedOnce
from agent_hooks.tool_changes import FileChange

MAXIMUM_REPORTED = 15
RULE_LINE = re.compile(r"^(?P<kind>\S+)\s+(?P<repository>\S+)\s+(?P<path>\S+)(?:\s+(?P<rest>.*))?$")


@dataclass(frozen=True)
class PathRule:
    repository: str
    pattern: str

    def applies_to(self, name: str, file: str) -> bool:
        return fnmatch.fnmatch(name, self.repository) and fnmatch.fnmatch(file, self.pattern)


@dataclass(frozen=True)
class LineRule:
    path: PathRule
    expression: re.Pattern[str]


@dataclass(frozen=True)
class ChangedFileRule:
    path: PathRule
    reason: str


@dataclass(frozen=True)
class Rules:
    added_lines: list[LineRule]
    changed_files: list[ChangedFileRule]
    removed_lines: list[LineRule]

    def has_rules(self) -> bool:
        return bool(self.added_lines or self.changed_files or self.removed_lines)

    def covers(self, name: str) -> bool:
        path_rules = [rule.path for rule in self.added_lines + self.removed_lines + self.changed_files]
        repositories = [rule.repository for rule in path_rules]

        return any(fnmatch.fnmatch(name, repository_pattern) for repository_pattern in repositories)


def load_rules() -> Rules:
    config = locations.config_file("weakening")
    line_rules: dict[str, list[LineRule]] = {"added": [], "removed": []}
    changed_files = []
    lines = config.read_text().splitlines() if config.is_file() else []

    for match in (RULE_LINE.match(line.strip()) for line in lines):
        if not match:
            continue

        path = PathRule(match["repository"], match["path"])
        rest = match["rest"] or ""

        if match["kind"] in line_rules and rest and patterns.is_valid_pattern(rest):
            line_rules[match["kind"]].append(LineRule(path, re.compile(rest)))
        elif match["kind"] == "changed":
            changed_files.append(ChangedFileRule(path, rest))

    return Rules(line_rules["added"], changed_files, line_rules["removed"])


def changed_finding(file: str, rule: ChangedFileRule) -> str:
    return file + (" changed: " + rule.reason if rule.reason else " changed, and it decides how the work is verified")


def removed_findings(rules: Rules, name: str, change: FileChange) -> list[str]:
    findings = []

    for rule in rules.removed_lines:
        if not rule.path.applies_to(name, change.file):
            continue

        removed = [text for text in change.added_lines.removed if rule.expression.search(text)]
        added_count = sum(bool(rule.expression.search(line.text)) for line in change.added_lines.not_moved)
        findings.extend(f"{change.file} removes: {text[:120]}" for text in removed[added_count:])

    return findings


def change_findings(rules: Rules, change: FileChange) -> list[str]:
    name = repository.repository_name(change.root)
    findings = [changed_finding(change.file, rule) for rule in rules.changed_files if rule.path.applies_to(name, change.file)]
    expressions = [rule.expression for rule in rules.added_lines if rule.path.applies_to(name, change.file)]
    matching_lines = [line for line in change.added_lines.not_moved if any(expression.search(line.text) for expression in expressions)]
    findings.extend(f"{change.file}:{line.number} adds: {line.text.strip()[:120]}" for line in matching_lines)
    findings.extend(removed_findings(rules, name, change))

    return findings


def findings(rules: Rules, session: str, change: FileChange) -> list[str]:
    change_reports = change_findings(rules, change)

    if not change_reports:
        return []

    return ReportedOnce("weakening", session).keep_new(change_reports, MAXIMUM_REPORTED)
