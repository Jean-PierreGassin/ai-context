import collections

from changes import git, is_test, matches_any


def changed_lines(root: str, base: str) -> dict[str, dict[str, list[str]]]:
    found: dict[str, dict[str, list[str]]] = {}
    path, in_header = "", False

    for line in git(root, "diff", "--no-ext-diff", "--no-renames", "-U0", base).splitlines():
        if line.startswith("diff --git "):
            path, in_header = line.split(" b/")[-1], True
        elif line.startswith("@@"):
            in_header = False
        elif line[:1] in {"-", "+"} and not in_header and any(map(str.isalnum, line)):
            found.setdefault(path, {"-": [], "+": []})[line[0]].append(line[1:].strip())

    return found


def without_reason(root: str, base: str, rule_files: list[str], goal: str) -> list[str]:
    changed = changed_lines(root, base)
    patterns = ["*AGENTS.md", "*CLAUDE.md", "*SKILL.md", *rule_files]
    watched = {path: lines for path, lines in changed.items() if is_test(path) or matches_any([path], patterns)}
    added = collections.Counter(line for lines in watched.values() for line in lines["+"])
    gone: dict[str, list[str]] = {path: [] for path in watched}

    for path, line in ((path, line) for path, lines in watched.items() for line in lines["-"]):
        if added[line]:
            added[line] -= 1
        else:
            gone[path].append(line)
    explained = [line.strip("-* `").partition(":") for line in goal.splitlines()]
    reasons = {path.strip("`") for path, _, reason in explained if reason.strip()}

    return [
        f"{path} lost or changed {len(lines)} lines, such as: {max(lines, key=len)}. "
        f"Say why in goal.md, on a line of its own: {path}: <reason>"
        for path, lines in gone.items()
        if lines and path not in reasons
    ]
