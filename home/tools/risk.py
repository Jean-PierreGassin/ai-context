import fnmatch
import pathlib
import re
import sys
import tomllib
from dataclasses import dataclass

import records
from changes import added_lines, changed_files, matches_any, merge_base, repository, setting, try_git, untracked_lines


@dataclass(frozen=True)
class Change:
    repository: str
    files: list[str]
    lines: list[str]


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


def category_level(categories: list[dict], change: Change) -> tuple[str, str]:
    found = {file_level(categories, change.repository, file) for file in change.files or [""]}

    return max(level for level, _ in found), ", ".join(sorted({name for _, name in found}))


def fired(trigger: dict, change: Change) -> bool:
    if trigger["kind"] == "path":
        return matches_any(change.files, [trigger["pattern"]])

    return any(re.search(trigger["pattern"], line) for line in change.lines)


def assess(settings: list[str], change: Change) -> tuple[str, list[str]]:
    meanings = ("summary only", "check the outcome", "the user reads the diff", "the user decides")
    categories, triggers = parse(settings)
    level, name = category_level(categories, change)
    hits = [trigger for trigger in triggers if fired(trigger, change)]
    level = max([level, *(hit["level"] for hit in hits)])
    reasons = [name, *(f"{hit['name']} {hit['level']}" for hit in hits)]
    follow_ups = [f"follow-up: {hit['follow_up']}" for hit in hits if hit["follow_up"]]

    return level, [f"{level}: {meanings[int(level[1])]} ({', '.join(reasons)})", *follow_ups]


def change_of(repo: str, base: str) -> Change:
    added = {**added_lines(repo, base), **untracked_lines(repo)}

    lines = [line for file_lines in added.values() for line in file_lines.values()]

    return Change(repository(repo), changed_files(repo, base), lines)


def rules() -> list[str]:
    return [*setting("risk"), *tomllib.loads(pathlib.Path(__file__).with_name("risk.toml").read_text())["rules"]]


def level_of(repo: str, base: str) -> str:
    return assess(rules(), change_of(repo, base))[0]


def main(arguments: list[str]) -> None:
    repo, *base = arguments or ["."]
    _, report = assess(rules(), change_of(repo, merge_base(repo, *base[:1])))
    commit = try_git(repo, "rev-parse", "HEAD")
    print("\n".join(report))
    print(f"final check {'passed' if records.passed_level(commit) else 'missing'} on {commit[:12]}")


if __name__ == "__main__":
    main(sys.argv[1:])
