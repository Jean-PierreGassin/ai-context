import pathlib
import shutil
import subprocess

from changes import SETTINGS


def add_commit_checks() -> None:
    lint = "python3 ~/.agents/tools/php_lint.py"
    wanted = [
        f"format * *.php {lint} pint $FILES",
        *(f"lint * *.php {lint} {tool} $FILES" for tool in ("rector", "phpstan")),
    ]
    path = SETTINGS / "commit"
    text = path.read_text() if path.is_file() else ""
    added = "".join(f"{line}\n" for line in wanted if line not in text.splitlines())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ("\n" if text and not text.endswith("\n") else "") + added)


def succeeds(command: list[str], seconds: int) -> bool:
    try:
        return subprocess.run(command, capture_output=True, timeout=seconds, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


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


if __name__ == "__main__":
    add_commit_checks()
    install_php_tools()
