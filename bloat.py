import fnmatch
import json
import pathlib
import sys
import tomllib

sys.path.insert(0, str(pathlib.Path(__file__).parent / "home" / "tools"))

from changes import git, merge_base, root_of, try_git

LIMITS = "limits.toml"
HOOK_FILES = ("home/claude/settings.json", "home/codex/hooks.json")


def hook_count(root: pathlib.Path) -> int:
    files = [root / name for name in HOOK_FILES if (root / name).is_file()]
    events = [event for file in files for event in json.loads(file.read_text()).get("hooks", {}).values()]

    return sum(len(group["hooks"]) for event in events for group in event)


def problems(root: pathlib.Path, limits: dict) -> list[str]:
    listed = git(str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0")
    found = []

    for path in listed:
        if not path or not (root / path).is_file():
            continue

        content = (root / path).read_bytes()
        sizes = {"lines": len(content.splitlines()), "bytes": len(content)}
        cap = next((cap for pattern, cap in limits["files"].items() if fnmatch.fnmatch(path, pattern)), None)

        if cap:
            found += [
                f"{path}: {size} {unit}, the cap is {cap[unit]}" for unit, size in sizes.items() if size > cap[unit]
            ]
        else:
            found.append(f"{path}: no cap in {LIMITS} covers this file")

    hooks, most = hook_count(root), limits["counts"]["hooks"]

    return [*found, f"{hooks} hooks, the cap is {most}"] if hooks > most else found


def main(arguments: list[str]) -> int:
    root = pathlib.Path(root_of(arguments[0] if arguments else "."))
    base = merge_base(str(root), *arguments[1:2])
    approved = try_git(str(root), "show", f"{base}:{LIMITS}")
    found = problems(root, tomllib.loads(approved or (root / LIMITS).read_text()))

    if approved and approved != (root / LIMITS).read_text().strip():
        changed = git(str(root), "diff", "--name-only", base).split()
        found += [f"{LIMITS} changes only in a pull request of its own"] if changed != [LIMITS] else []

    print("\n".join(found) or "within limits")

    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
