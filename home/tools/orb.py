import json
import os
import pathlib
import shutil
import subprocess

import installs
from changes import SETTINGS
from installs import succeeds


def add_commit_checks() -> None:
    lint = "python3 ~/.agents/tools/php_lint.py"
    wanted = [
        *(f"lint * *.php {lint} {tool} $FILES" for tool in ("pint", "rector", "phpstan")),
        "lint * *.py python3 ~/.agents/tools/lint.py ruff $FILES",
        "lint * *.go python3 ~/.agents/tools/go_lint.py gofmt $FILES",
        "lint * *.go python3 ~/.agents/tools/go_lint.py lint $FILES",
        "lint * *.tf,*.tfvars python3 ~/.agents/tools/tf_lint.py fmt $FILES",
        "lint * *.tf,*.tfvars python3 ~/.agents/tools/tf_lint.py tflint $FILES",
        "lint * * python3 ~/.agents/tools/shell_lint.py shfmt $FILES",
        "lint * * python3 ~/.agents/tools/shell_lint.py shellcheck $FILES",
        "lint * *.rs,*Cargo.toml python3 ~/.agents/tools/rust_lint.py clippy $FILES",
    ]
    retired = [f"format * *.php {lint} pint $FILES"]
    path = SETTINGS / "commit"
    kept = path.read_text().splitlines(keepends=True) if path.is_file() else []
    text = "".join(line for line in kept if line.strip() not in retired)
    added = "".join(f"{line}\n" for line in wanted if line not in text.splitlines())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ("\n" if text and not text.endswith("\n") else "") + added)


def sign_in_to_jira() -> None:
    email, token = os.environ.get("ACLI_EMAIL", ""), os.environ.get("ACLI_API_TOKEN", "")
    sign_in_seconds = 60

    if not (email and token and shutil.which("acli")) or succeeds(["acli", "jira", "auth", "status"], sign_in_seconds):
        return

    site = os.environ.get("ACLI_SITE") or email.rpartition("@")[2].split(".")[0] + ".atlassian.net"
    succeeds(["acli", "jira", "auth", "login", "--site", site, "--email", email, "--token"], sign_in_seconds, token)


def put_amp_first_in_devbox() -> None:
    amp_bin = pathlib.Path.home() / ".amp/bin"
    workspace = pathlib.Path.home() / "workspace"

    for config in [workspace / "devbox.json", *workspace.glob("*/devbox.json")]:
        try:
            first = str(json.loads(config.read_text()).get("env", {}).get("PATH", "")).split(":")[0]
        except (OSError, ValueError, AttributeError):
            continue

        if not first.startswith("$PWD/") or not amp_bin.is_dir():
            continue

        relative = first.removeprefix("$PWD/")
        missing = [entry for entry in amp_bin.iterdir() if not os.path.lexists(config.parent / relative / entry.name)]
        (config.parent / relative).mkdir(parents=True, exist_ok=True)

        for entry in missing:
            (config.parent / relative / entry.name).symlink_to(entry)

        git_path = ["git", "-C", str(config.parent), "rev-parse", "--git-path", "info/exclude"]
        exclude = subprocess.run(git_path, capture_output=True, text=True, check=False).stdout.strip()

        if exclude and missing:
            (config.parent / exclude).parent.mkdir(parents=True, exist_ok=True)

            with (config.parent / exclude).open("a") as file:
                file.writelines(f"/{relative}/{entry.name}\n" for entry in missing)


if __name__ == "__main__":
    for step in (sign_in_to_jira, put_amp_first_in_devbox):
        try:
            step()
        except OSError:
            pass

    add_commit_checks()
    installs.install_for(installs.languages())
