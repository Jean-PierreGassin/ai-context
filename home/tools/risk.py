import fnmatch
import pathlib
import re
import sys
import tomllib
from dataclasses import dataclass

import records
from changes import added_lines, changed_files, matches_any, merge_base, repository, setting, try_git
from untracked import untracked_lines


@dataclass(frozen=True)
class Change:
    repository: str
    files: list[str]
    lines: dict[str, list[str]]


def parse(lines: list[str]) -> tuple[list[dict], list[dict]]:
    level = r"(?P<level>L[0-3])"
    category_rule = rf"category (?P<name>\S+) {level} (?P<repository>\S+)(?: (?P<paths>.+))?"
    trigger_rule = rf"trigger (?P<name>\S+) {level} (?P<kind>path|line) (?P<pattern>.+?)"
    follow_up = r"(?: -- (?P<follow_up>.+))?"
    categories, triggers = [], []

    for line in lines:
        text = " ".join(line.split()) if line.startswith("category") else line

        if category := re.fullmatch(category_rule, text):
            categories.append(category.groupdict())
        elif trigger := re.fullmatch(trigger_rule + follow_up, text):
            triggers.append(trigger.groupdict())
        else:
            raise SystemExit(f"risk settings: cannot read `{line}`")

    return categories, triggers


def file_level(categories: list[dict], repository: str, file: str) -> tuple[str, str]:
    for category in categories:
        paths = (category["paths"] or "*").split()

        if fnmatch.fnmatch(repository, category["repository"].lower()) and matches_any([file], paths):
            return category["level"], category["name"]

    return "L2", "no category matches"


def named(files: list[str]) -> str:
    most = 3
    shown = ", ".join(files[:most]) or "this change"

    return f"{shown} and {len(files) - most} more" if len(files) > most else shown


def category_reasons(categories: list[dict], change: Change, triggered: set[str]) -> list[tuple[str, str]]:
    groups: dict[tuple[str, str], list[str]] = {}

    for file in change.files:
        groups.setdefault(file_level(categories, change.repository, file), []).append(file)

    return [
        (level, f"no risk rule covers {named(files)}, so it defaults to L2")
        if name == "no category matches"
        else (level, f"the `{name}` rule ({level}) covers {named(files)}")
        for (level, name), all_files in (groups or {file_level(categories, change.repository, ""): []}).items()
        if (files := [file for file in all_files if name != "no category matches" or file not in triggered])
        or not all_files
    ]


def trigger_reason(trigger: dict, change: Change) -> str:
    rule = f"set off the `{trigger['name']}` rule ({trigger['level']})"

    if trigger["kind"] == "path":
        files = [file for file in change.files if matches_any([file], [trigger["pattern"]])]
        return f"{named(files)} {rule}" if files else ""

    files = [file for file, lines in change.lines.items() if any(re.search(trigger["pattern"], line) for line in lines)]

    return f"a changed line in {named(files)} {rule}" if files else ""


def assess(settings: list[str], change: Change) -> tuple[str, list[str]]:
    meanings = ("summary only", "you check the result", "you read the diff", "you decide")
    categories, triggers = parse(settings)
    hits = [(trigger, reason) for trigger in triggers if (reason := trigger_reason(trigger, change))]
    triggered = {
        file
        for trigger, _ in hits
        if trigger["kind"] == "path" and trigger["level"] >= "L2"
        for file in change.files
        if matches_any([file], [trigger["pattern"]])
    }
    found = [*category_reasons(categories, change, triggered), *((hit["level"], reason) for hit, reason in hits)]
    level = max(level for level, _ in found)
    because = "; ".join(reason for at, reason in found if at == level)
    follow_ups = [f"follow-up: {hit['follow_up']}" for hit, _ in hits if hit["follow_up"]]

    return level, [f"{level} ({meanings[int(level[1])]}): {because}", *follow_ups]


def change_of(repo: str, base: str) -> Change:
    added = {**added_lines(repo, base), **untracked_lines(repo)}

    lines = {file: list(file_lines.values()) for file, file_lines in added.items()}

    return Change(repository(repo), changed_files(repo, base), lines)


def rules() -> list[str]:
    return [*setting("risk"), *tomllib.loads(pathlib.Path(__file__).with_name("risk.toml").read_text())["rules"]]


def level_of(repo: str, base: str) -> tuple[str, str]:
    level, report = assess(rules(), change_of(repo, base))

    return level, report[0].split(": ", 1)[1]


def main(arguments: list[str]) -> None:
    repo, *base = arguments or ["."]
    _, report = assess(rules(), change_of(repo, merge_base(repo, *base[:1])))
    commit = try_git(repo, "rev-parse", "HEAD")
    print("\n".join(report))
    print(f"final check {'passed' if records.passed_level(commit) else 'missing'} on {commit[:12]}")


if __name__ == "__main__":
    main(sys.argv[1:])
