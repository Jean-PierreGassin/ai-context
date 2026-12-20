import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import time

import checks
import policy
import roundtrip
import toolset
from changes import git, last_commit, merge_base, root_of, try_git
from commit_line import run
from report import changed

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


def check(root: str, how: str, base: str) -> int:
    files, start = files_of(root, how, base)
    hook_seconds = 60
    found = checks.findings(root, files, start, time.monotonic() + hook_seconds) if files else []
    blocking = checks.blocking(root, found)
    observed = [f"(observe) {text}" for _, text in found if text not in blocking]

    if found:
        print("\n".join([checks.INTRO, *blocking, *observed]), file=sys.stderr)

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


def hook(root: str) -> int:
    if try_git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        return 0

    return check(root, "staged", "")


def doctor(root: str) -> list[str]:
    version = try_git(root, "version").removeprefix("git version ")
    major, minor = (int(part) for part in version.split(".")[:2]) if version else (0, 0)
    first_with_config_hooks = (2, 54)
    hooks_work = (major, minor) >= first_with_config_hooks
    installed = try_git(root, "config", "--global", "hook.ai-context.command") == HOOK_COMMAND
    found = [f"git {version}: {'config hooks work' if hooks_work else 'too old for config hooks, need 2.54'}"]
    found.append(f"global commit hook: {'installed' if installed else 'not installed, run: eng.py hook install'}")

    for language, names in TOOLS.items():
        path = f"{toolset.BIN}{os.pathsep}{os.environ.get('PATH', '')}"
        shown = [f"{name} {'ok' if shutil.which(name, path=path) else 'missing'}" for name in names]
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


def tools() -> str:
    try:
        return toolset.install()
    except (SystemExit, OSError, subprocess.SubprocessError) as error:
        return f"the locked tools are not installed ({error}); run eng.py tools to try again"


def show(lines: list[str]) -> int:
    print("\n".join(lines))

    return 0


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="eng", description="Run my checks the same way everywhere.")
    parser.add_argument("command", choices=("check", "fix", "explain", "doctor", "hook", "tools", "setup"))
    parser.add_argument("what", nargs="?", default="", help="hook: pre-commit, install or uninstall")
    parser.add_argument("--staged", action="store_true", help="check the staged files")
    parser.add_argument("--base", default="", help="check everything since this branch left REF")
    options = parser.parse_args(arguments)
    root = root_of(".")

    if options.command in ("tools", "setup"):
        install_hook(should_remove=False) if options.command == "setup" else None
        return show([tools()])

    if options.command == "hook" and options.what in ("install", "uninstall"):
        return install_hook(should_remove=options.what == "uninstall")

    if not root:
        raise SystemExit("eng: not inside a Git repository")

    how = "staged" if options.staged else "base" if options.base else "changed"
    commands = {
        "hook": lambda: hook(root),
        "check": lambda: check(root, how, options.base),
        "fix": lambda: fix(root),
        "explain": lambda: show(checks.explain(root, files_of(root, how, options.base)[0])),
        "doctor": lambda: show(doctor(root)),
    }

    return commands[options.command]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
