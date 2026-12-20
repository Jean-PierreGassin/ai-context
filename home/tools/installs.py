import pathlib
import shutil
import subprocess

from changes import try_git
from shell_lint import is_shell_script

INSTALL_SECONDS = 300


def succeeds(command: list[str], seconds: int, given: str = "") -> bool:
    try:
        done = subprocess.run(command, input=given, capture_output=True, text=True, timeout=seconds, check=False)
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def repositories() -> list[pathlib.Path]:
    workspace = pathlib.Path.home() / "workspace"

    return [path.parent for glob in (".git", "*/.git", "*/*/.git") for path in sorted(workspace.glob(glob))]


def languages() -> set[str]:
    git = ["ls-files", "--cached", "--others", "--exclude-standard"]
    listed = [(repo, name) for repo in repositories() for name in try_git(str(repo), *git).splitlines()]
    scripts = [(repo, name) for repo, name in listed if not pathlib.Path(name).suffix and (repo / name).is_file()]

    return {pathlib.Path(name).suffix for _, name in listed} | {".sh" for each in scripts if is_shell_script(*each)}


def install_php_tools() -> None:
    apt = ["sudo", "-n", "apt-get", "install", "-y", "-qq", "php-cli", "php-mbstring", "php-xml", "php-curl", "php-zip"]
    apt += ["unzip", "composer"]
    has_php = shutil.which("php") and shutil.which("composer") or succeeds(apt, INSTALL_SECONDS)
    has_php = (
        has_php
        or succeeds(["sudo", "-n", "apt-get", "update", "-qq"], INSTALL_SECONDS)
        and succeeds(apt, INSTALL_SECONDS)
    )
    has_tools = all(
        (pathlib.Path.home() / ".config/composer/vendor/bin" / name).is_file() for name in ("pint", "rector", "phpstan")
    )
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
        succeeds(composer, INSTALL_SECONDS)


def install_ruff() -> None:
    if shutil.which("uv") and not shutil.which("ruff"):
        succeeds(["uv", "tool", "install", "-q", "ruff"], INSTALL_SECONDS)


def install_shell_tools() -> None:
    missing = [tool for tool in ("shellcheck", "shfmt") if not shutil.which(tool)]
    apt = ["sudo", "-n", "apt-get", "install", "-y", "-qq", *missing]

    if missing and not succeeds(apt, INSTALL_SECONDS):
        succeeds(["sudo", "-n", "apt-get", "update", "-qq"], INSTALL_SECONDS) and succeeds(apt, INSTALL_SECONDS)


def install_for(found: set[str]) -> None:
    steps = {".php": install_php_tools, ".py": install_ruff, ".sh": install_shell_tools, ".bash": install_shell_tools}
    steps |= {".bats": install_shell_tools}

    for step in dict.fromkeys(steps[suffix] for suffix in sorted(found & steps.keys())):
        step()


if __name__ == "__main__":
    install_for(languages())
