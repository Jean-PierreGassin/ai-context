import json
import os
import pathlib
import shutil
import subprocess

from changes import SETTINGS, checkouts


def add_commit_checks() -> None:
    lint = "python3 ~/.agents/tools/php_lint.py"
    wanted = [
        *(f"lint * *.php {lint} {tool} $FILES" for tool in ("pint", "rector", "phpstan")),
        "lint * *.py python3 ~/.agents/tools/lint.py ruff $FILES",
        "lint * *.rs,*Cargo.toml python3 ~/.agents/tools/rust_lint.py clippy $FILES",
    ]
    retired = [f"format * *.php {lint} pint $FILES"]
    path = SETTINGS / "commit"
    kept = path.read_text().splitlines(keepends=True) if path.is_file() else []
    text = "".join(line for line in kept if line.strip() not in retired)
    added = "".join(f"{line}\n" for line in wanted if line not in text.splitlines())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ("\n" if text and not text.endswith("\n") else "") + added)


def succeeds(command: list[str], seconds: int, given: str = "", folder: str | None = None) -> bool:
    try:
        done = subprocess.run(
            command, input=given, cwd=folder, capture_output=True, text=True, timeout=seconds, check=False
        )
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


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


def install_php_tools() -> None:
    install_seconds = 300
    apt = ["sudo", "-n", "apt-get", "install", "-y", "-qq", "php-cli", "php-mbstring", "php-xml", "php-curl", "php-zip"]
    apt += ["unzip", "composer"]
    has_php = shutil.which("php") or succeeds(apt, install_seconds)
    has_php = (
        has_php
        or succeeds(["sudo", "-n", "apt-get", "update", "-qq"], install_seconds)
        and succeeds(apt, install_seconds)
    )
    has_tools = (pathlib.Path.home() / ".config/composer/vendor/bin/rector").is_file()
    composer = [
        "composer",
        "global",
        "require",
        "-q",
        "--no-interaction",
        "laravel/pint",
        "rector/rector",
        "phpstan/phpstan",
    ]

    if has_php and shutil.which("composer") and not has_tools:
        succeeds(composer, install_seconds)


def install_lint_tools() -> None:
    install_seconds = 300

    if shutil.which("uv") and not shutil.which("ruff"):
        succeeds(["uv", "tool", "install", "-q", "ruff"], install_seconds)

    if shutil.which("rustup") and not succeeds(["cargo", "clippy", "--version"], install_seconds):
        succeeds(["rustup", "component", "add", "clippy"], install_seconds)

    pins = ("rust-toolchain.toml", "rust-toolchain")
    pinned = [
        folder
        for folder in checkouts()
        if shutil.which("rustup") and any(pathlib.Path(folder, pin).is_file() for pin in pins)
    ]

    for folder in pinned:
        succeeds(["rustup", "toolchain", "install"], install_seconds, folder=folder)


if __name__ == "__main__":
    for step in (sign_in_to_jira, put_amp_first_in_devbox):
        try:
            step()
        except OSError:
            pass

    add_commit_checks()
    install_php_tools()
    install_lint_tools()
