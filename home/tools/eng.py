import argparse
import shutil
import subprocess
import sys
import time

import checks
import style
from changes import added_lines, git, last_commit, merge_base, root_of, try_git
from untracked import written_lines

HOOK_COMMAND = "test ! -f ~/.agents/tools/eng.py || python3 -B ~/.agents/tools/eng.py hook pre-commit"
TOOLS = {
    "Python": ["ruff"],
    "PHP": ["php", "composer", "pint", "rector", "phpstan"],
    "Go": ["go", "gofmt", "golangci-lint"],
    "Terraform": ["tflint", "tofu", "terraform"],
    "Shell": ["shellcheck", "shfmt"],
    "Rust": ["cargo"],
    "TypeScript": ["node"],
}


def files_of(root: str, how: str, base: str) -> tuple[list[str], str]:
    if how == "staged":
        return git(root, "diff", "--cached", "--name-only", "--diff-filter=d", "-z").split("\0")[:-1], last_commit(root)

    start = merge_base(root, base) if how == "base" else last_commit(root)
    names = git(root, "diff", "--name-only", "--diff-filter=d", "-z", start).split("\0")[:-1]
    names += try_git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")

    return sorted({name for name in names if name}), start


def findings(root: str, files: list[str], start: str, seconds: int) -> list[str]:
    deadline = time.monotonic() + seconds
    found = checks.run_lint(root, files, deadline, {"AI_CONTEXT_BASE": start})
    lines = added_lines(root, start) | written_lines(root)

    return found + style.open_findings(root, {path: lines[path] for path in files if path in lines}, start)


def check(root: str, how: str, base: str, *, should_block: bool) -> int:
    files, start = files_of(root, how, base)
    hook_seconds = 60
    found = findings(root, files, start, hook_seconds) if files else []

    if not found:
        return 0

    mode = "" if should_block else "Observe only, nothing blocks here:\n"
    print("\n".join([mode + checks.INTRO, *found]), file=sys.stderr)

    return 1 if should_block else 0


def hook(root: str) -> int:
    if try_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        return 0

    return check(root, "staged", "", should_block=checks.enforces(root))


def doctor(root: str) -> list[str]:
    version = try_git(root, "version").removeprefix("git version ")
    major, minor = (int(part) for part in version.split(".")[:2]) if version else (0, 0)
    first_with_config_hooks = (2, 54)
    hooks_work = (major, minor) >= first_with_config_hooks
    installed = try_git(root, "config", "--global", "hook.ai-context.command") == HOOK_COMMAND
    found = [f"git {version}: {'config hooks work' if hooks_work else 'too old for config hooks, need 2.54'}"]
    found.append(f"global commit hook: {'installed' if installed else 'not installed, run: eng.py hook install'}")

    for language, names in TOOLS.items():
        shown = [f"{name} {'ok' if shutil.which(name) else 'missing'}" for name in names]
        found.append(f"{language}: {', '.join(shown)}")

    return found


def install_hook(*, should_remove: bool) -> int:
    settings = {"event": "pre-commit", "command": HOOK_COMMAND}

    for key, value in settings.items():
        name = f"hook.ai-context.{key}"
        action = ["--unset-all", name] if should_remove else [name, value]
        subprocess.run(["git", "config", "--global", *action], check=False)

    print("removed the ai-context commit hook" if should_remove else "installed the ai-context commit hook")

    return 0


def show(lines: list[str]) -> int:
    print("\n".join(lines))

    return 0


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="eng", description="Run my checks the same way everywhere.")
    parser.add_argument("command", choices=("check", "explain", "doctor", "hook"))
    parser.add_argument("what", nargs="?", default="", help="hook: pre-commit, install or uninstall")
    parser.add_argument("--staged", action="store_true", help="check the staged files")
    parser.add_argument("--base", default="", help="check everything since this branch left REF")
    parser.add_argument("--repo", default=".")
    options = parser.parse_args(arguments)
    root = root_of(options.repo)

    if options.command == "hook" and options.what in ("install", "uninstall"):
        return install_hook(should_remove=options.what == "uninstall")

    if not root:
        raise SystemExit("eng: not inside a Git repository")

    how = "staged" if options.staged else "base" if options.base else "changed"
    commands = {
        "hook": lambda: hook(root),
        "check": lambda: check(root, how, options.base, should_block=True),
        "explain": lambda: show(checks.explain(root, files_of(root, how, options.base)[0])),
        "doctor": lambda: show(doctor(root)),
    }

    return commands[options.command]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
