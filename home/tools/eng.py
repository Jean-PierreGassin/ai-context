import argparse
import pathlib
import sys
import time

import checks
import commit_message
import doctor
import policy
import roundtrip
import toolset
from changes import git, last_commit, merge_base, root_of, try_git
from commit_line import run
from report import changed


def files_of(root: str, how: str, base: str) -> tuple[list[str], str]:
    if how == "staged":
        return git(root, "diff", "--cached", "--name-only", "--diff-filter=d", "-z").split("\0")[:-1], last_commit(root)

    start = merge_base(root, base) if how == "base" else last_commit(root)
    names = git(root, "diff", "--name-only", "--diff-filter=d", "-z", start).split("\0")[:-1]
    names += try_git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")

    return sorted({name for name in names if name}), start


def check(root: str, how: str, base: str, tier: str = "all", seconds: int = 60) -> int:
    files, start = files_of(root, how, base)
    found = checks.findings(root, files, start, time.monotonic() + seconds, tier) if files else []
    blocking = checks.blocking(root, found)
    observed = [f"(observe) {text}" for name, text in found if text not in blocking and name != "skipped"]
    skips = [text for name, text in found if name == "skipped" and tier != "fast"]

    if blocking or observed:
        print("\n".join([checks.INTRO, *blocking, *observed]), file=sys.stderr)

    print("\n".join(skips), file=sys.stderr) if skips else None

    return 1 if blocking else 0


def fix(root: str) -> int:
    files = files_of(root, "changed", "")[0]
    owned = [path for path in files if not policy.project_formats(root, path)]

    for command, paths in checks.planned("format", root, owned):
        print(run(command, root, paths) or f"formatted {len(paths)} files with {policy.name_of(command)}")

    for path in sorted(set(files) - set(owned)):
        commands = [command for command, _ in checks.planned("format", root, [path])]
        conflict = roundtrip.verdict(pathlib.Path(root), path, commands, set(changed(root).get(path, {})))
        print(f"left {path}: the project's formatter owns its layout" + (f"\n  {conflict}" if conflict else ""))

    return 0


def hook(root: str, event: str, given: list[str]) -> int:
    push_seconds = 240

    if try_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        return 0

    by_event = {
        "commit-msg": lambda: commit_message.check(root, given[0]),
        "pre-push": lambda: check(root, "base", "", "slow", push_seconds),
    }

    return by_event.get(event, lambda: check(root, "staged", "", "fast"))()


def show(lines: list[str]) -> int:
    print("\n".join(lines))

    return 0


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="eng", description="Run my checks the same way everywhere.")
    parser.add_argument("command", choices=("check", "fix", "explain", "doctor", "hook", "tools", "setup"))
    parser.add_argument("what", nargs="?", default="", help="hook: pre-commit, pre-push, install or uninstall")
    parser.add_argument("--staged", action="store_true", help="check the staged files")
    parser.add_argument("--base", default="", help="check everything since this branch left REF")
    options, given = parser.parse_known_args(arguments)
    root = root_of(".")

    if options.command in ("tools", "setup"):
        doctor.install_hooks(should_remove=False) if options.command == "setup" else None
        return show([toolset.installed_or_why()])

    if options.command == "hook" and options.what in ("install", "uninstall"):
        return doctor.install_hooks(should_remove=options.what == "uninstall")

    if not root:
        raise SystemExit("eng: not inside a Git repository")

    how = "staged" if options.staged else "base" if options.base else "changed"
    commands = {
        "hook": lambda: hook(root, options.what, given),
        "check": lambda: check(root, how, options.base),
        "fix": lambda: fix(root),
        "explain": lambda: show(checks.explain(root, files_of(root, how, options.base)[0])),
        "doctor": lambda: show(doctor.doctor(root)),
    }

    return commands[options.command]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
