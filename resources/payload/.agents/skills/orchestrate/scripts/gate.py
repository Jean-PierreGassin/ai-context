#!/usr/bin/env python3
from __future__ import annotations

import argparse
import dataclasses
import fnmatch
import importlib
import pathlib
import re
import subprocess
import sys

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
locations = importlib.import_module("agent_hooks.locations")
merge_gate = importlib.import_module("agent_hooks.merge_gate")
patterns = importlib.import_module("agent_hooks.patterns")
proof = importlib.import_module("agent_hooks.proof")
work_hours = importlib.import_module("work_hours")

REVIEW_DEPTHS = ("the user sees the summary", "the user checks the outcome against the ticket", "the user reads the diff", "the user decides")
UNMATCHED_LEVEL = 2
OTHER_KEYWORDS = ("teardown", "siblings", "intake", "promote-after", *work_hours.KEYWORDS)
TRUNK_CANDIDATES = ("origin/HEAD", "origin/main", "origin/master", "main", "master")
EXCERPT_LENGTH = 80
CATEGORY_USAGE = "category needs <name> <level L0-L3> <owner/repo glob> [<path glob>...]"
TRIGGER_USAGE = "trigger needs <name> <floor L0-L3> [in <owner/repo>] path <glob>|line <regex> [-- <follow-up for the user>]"


@dataclasses.dataclass(frozen=True)
class Category:
    name: str
    level: int
    repository: str
    paths: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Trigger:
    name: str
    floor: int
    kind: str
    pattern: str
    follow_up: str
    repository: str


def level_value(text: str) -> int | None:
    value = text.upper().removeprefix("L")

    return int(value) if value.isdigit() and int(value) < len(REVIEW_DEPTHS) else None


def parse_rules(lines: list[str]) -> tuple[list[Category], list[Trigger], list[str]]:
    categories, triggers, problems = [], [], []

    for number, line in enumerate(lines, start=1):
        keyword = line.split(maxsplit=1)[:1]

        if not keyword or keyword[0].startswith("#") or keyword[0] in OTHER_KEYWORDS:
            continue

        rule, problem = rule_of(keyword[0], line)

        if problem:
            problems.append("line " + str(number) + ": " + problem)
        elif isinstance(rule, Category) and rule.name in {category.name for category in categories}:
            problems.append("line " + str(number) + ": category " + rule.name + " is already named on an earlier line")
        elif isinstance(rule, Category):
            categories.append(rule)
        else:
            triggers.append(rule)

    return categories, triggers, problems


def rule_of(keyword: str, line: str) -> tuple[Category | Trigger | None, str]:
    rule_keywords = ("category", "trigger")

    if keyword == "category":
        return category_rule(line.split())

    if keyword == "trigger":
        return trigger_rule(line)

    return None, "unknown rule " + keyword + "; rules start with " + ", ".join((*rule_keywords, *OTHER_KEYWORDS))


def category_rule(words: list[str]) -> tuple[Category | None, str]:
    fixed_words = 4

    if len(words) < fixed_words:
        return None, CATEGORY_USAGE

    _, name, level, repository, *paths = words

    if level_value(level) is None:
        return None, CATEGORY_USAGE

    return Category(name, level_value(level), repository.lower(), tuple(paths)), ""


def trigger_rule(line: str) -> tuple[Trigger | None, str]:
    fixed_words = 5
    repository_scope = "in"
    scope_index = 3
    trigger_kinds = ("path", "line")
    follow_up_separator = " -- "
    scoped = line.split()[scope_index:scope_index + 1] == [repository_scope]
    scope_words = 2 if scoped else 0
    words = line.split(maxsplit=fixed_words - 1 + scope_words)

    if len(words) < fixed_words + scope_words:
        return None, TRIGGER_USAGE

    _, name, floor = words[:3]
    repository = words[4].lower() if scoped else ""
    kind, rest = words[3 + scope_words:]
    pattern, _, follow_up = rest.partition(follow_up_separator)

    if level_value(floor) is None or kind not in trigger_kinds or (kind == "path" and len(pattern.split()) != 1):
        return None, TRIGGER_USAGE

    if kind == "line" and not patterns.is_valid_pattern(pattern.strip()):
        return None, "trigger " + name + " has an invalid regex"

    return Trigger(name, level_value(floor), kind, pattern.strip(), follow_up.strip(), repository), ""


def git(folder: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", folder, "-c", "core.quotePath=false", *arguments], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, check=False)


def repository_of(folder: str) -> str:
    return merge_gate.repository_from_url(git(folder, "remote", "get-url", "origin").stdout)


def default_base(folder: str) -> str:
    return next((candidate for candidate in TRUNK_CANDIDATES if git(folder, "rev-parse", "--verify", "--quiet", candidate).returncode == 0), "")


def changes(folder: str, base: str) -> tuple[list[str], list[tuple[str, str]]] | None:
    names = git(folder, "diff", "--no-ext-diff", "--name-only", "-z", base + "...HEAD")
    patch = git(folder, "diff", "--no-ext-diff", "--unified=0", "--no-color", base + "...HEAD")

    if names.returncode != 0 or patch.returncode != 0:
        return None

    added, current = [], ""

    for line in patch.stdout.splitlines():
        if line.startswith("+++ "):
            current = line.removeprefix("+++ ").removeprefix("b/")
        elif line.startswith("+"):
            added.append((current, line[1:]))

    return [name for name in names.stdout.split("\0") if name], added


def matching_category(categories: list[Category], repository: str, files: list[str]) -> Category | None:
    in_repository = [category for category in categories if fnmatch.fnmatch(repository, category.repository)]

    return next((category for category in in_repository if not category.paths or any(fnmatch.fnmatch(name, glob) for name in files for glob in category.paths)), None)


def trigger_hits(trigger: Trigger, files: list[str], added: list[tuple[str, str]]) -> list[str]:
    if trigger.kind == "path":
        return [name for name in files if fnmatch.fnmatch(name, trigger.pattern)]

    pattern = re.compile(trigger.pattern)

    return [name + ": " + text.strip()[:EXCERPT_LENGTH] for name, text in added if pattern.search(text)]


def category_line(category: Category | None) -> str:
    return "category " + category.name + " L" + str(category.level) if category else "category none matched, so L" + str(UNMATCHED_LEVEL)


def proof_line(folder: str, files: list[str]) -> str:
    shown_commit_length = 12
    commit = proof.committed_head(folder)

    if not commit:
        return "proof missing: the checkout has uncommitted changes"

    missing = proof.missing(commit, files)

    return "proof missing for " + commit[:shown_commit_length] + ": " + ", ".join(missing) if missing else "proof complete for " + commit


def assessment(categories: list[Category], triggers: list[Trigger], repository: str, files: list[str], added: list[tuple[str, str]]) -> list[str]:
    category = matching_category(categories, repository, files)
    category_level = category.level if category else UNMATCHED_LEVEL
    hits = [(trigger, trigger_hits(trigger, files, added)) for trigger in triggers if trigger.repository in ("", repository)]
    fired = [(trigger, found) for trigger, found in hits if found]
    level = max([category_level, *(trigger.floor for trigger, _ in fired)])
    trigger_lines = ["trigger " + trigger.name + " L" + str(trigger.floor) + board.SEPARATOR + found[0] + (" (+" + str(len(found) - 1) + ")" if len(found) > 1 else "") for trigger, found in fired]
    team = ["team review: " + ", ".join(trigger.name for trigger, _ in fired)] if fired else []
    follow_ups = ["follow-up: " + trigger.follow_up for trigger, _ in fired if trigger.follow_up]

    return ["level L" + str(level) + ": " + REVIEW_DEPTHS[level], category_line(category), *trigger_lines, *team, *follow_ups]


def check(folder: str, base: str) -> int:
    categories, triggers, problems = parse_rules(locations.config_lines(board.STATE_NAME))

    if problems:
        print("\n".join(["gate rules in " + str(locations.config_file(board.STATE_NAME)) + " need fixing:", *problems]), file=sys.stderr)
        return 1

    chosen_base = base or default_base(folder)
    changed = changes(folder, chosen_base) if chosen_base else None

    if changed is None:
        print("gate: could not diff " + folder + " against " + (chosen_base or "a trunk branch"), file=sys.stderr)
        return 1

    files, added = changed
    print("\n".join([*assessment(categories, triggers, repository_of(folder), files, added), proof_line(folder, files)]))

    return 0


def main(arguments: list[str]) -> int:
    options = argparse.ArgumentParser(description="Rate a branch's change against the user's gate rules before it is pushed or brought to them.")
    options.add_argument("folder")
    options.add_argument("--base", default="", help="ref to diff against; defaults to the first of " + ", ".join(TRUNK_CANDIDATES) + " that exists")
    chosen = options.parse_args(arguments)

    return check(chosen.folder, chosen.base)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
