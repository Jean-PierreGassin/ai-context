import os
import shutil
import subprocess

import devbox
import toolset
from changes import try_git

ENG = "test ! -f ~/.agents/tools/eng.py || python3 -B ~/.agents/tools/eng.py hook"
HOOKS = {"ai-context": "pre-commit", "ai-context-push": "pre-push", "ai-context-message": "commit-msg"}
TOOLS = {
    "Python": ["ruff"],
    "PHP": ["php", "composer", "pint", "rector", "phpstan"],
    "Go": ["go", "gofmt", "golangci-lint"],
    "Terraform": ["tflint", "tofu", "terraform"],
    "Shell": ["shellcheck", "shfmt"],
    "Rust": ["cargo"],
    "TypeScript": ["node"],
}


def doctor(root: str) -> list[str]:
    version = try_git(root, "version").removeprefix("git version ")
    major, minor = (int(part) for part in version.split(".")[:2]) if version else (0, 0)
    first_with_config_hooks = (2, 54)
    hooks_work = (major, minor) >= first_with_config_hooks
    found = [f"git {version}: {'config hooks work' if hooks_work else 'too old for config hooks, need 2.54'}"]

    for name, event in HOOKS.items():
        installed = try_git(root, "config", "--global", f"hook.{name}.command") == f"{ENG} {event}"
        found.append(f"global {event} hook: {'installed' if installed else 'not installed, run: eng.py hook install'}")

    path = devbox.environment(root, f"{toolset.BIN}{os.pathsep}{os.environ.get('PATH', '')}")["PATH"]

    for language, names in TOOLS.items():
        shown = [f"{name} {'ok' if shutil.which(name, path=path) else 'missing'}" for name in names]
        found.append(f"{language}: {', '.join(shown)}")

    return found


def install_hooks(*, should_remove: bool) -> int:
    for name, event in HOOKS.items():
        for key, value in {"event": event, "command": f"{ENG} {event}"}.items():
            setting = f"hook.{name}.{key}"
            action = ["--unset-all", setting] if should_remove else [setting, value]
            subprocess.run(["git", "config", "--global", *action], check=False)

    print(
        "removed the ai-context commit and push hooks"
        if should_remove
        else "installed the ai-context commit and push hooks"
    )

    return 0
