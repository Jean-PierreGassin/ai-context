import pathlib
import shutil
import subprocess
import sys

from changes import try_git
from go_install import built_with, install_go
from go_project import GOLANGCI_PACKAGE, PINNED, golangci_pin

INSTALL_SECONDS = 300
WARM_SECONDS = 900


def succeeds(command: list[str], seconds: int, given: str = "", folder: pathlib.Path | None = None) -> bool:
    try:
        done = subprocess.run(
            command, input=given, cwd=folder, capture_output=True, text=True, timeout=seconds, check=False
        )
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def repositories() -> list[pathlib.Path]:
    workspace = pathlib.Path.home() / "workspace"

    return [path.parent for glob in (".git", "*/.git", "*/*/.git") for path in sorted(workspace.glob(glob))]


def languages() -> set[str]:
    listed = [try_git(str(repo), "ls-files", "--cached", "--others", "--exclude-standard") for repo in repositories()]

    return {pathlib.Path(name).suffix for text in listed for name in text.splitlines()}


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


def install_go_tools() -> None:
    local = pathlib.Path.home() / ".local"
    found = [
        (repo, mod.parent)
        for repo in repositories()
        for glob in ("go.mod", "*/go.mod", "*/*/go.mod")
        for mod in repo.glob(glob)
    ]
    newest = install_go(local, [module for _, module in found], INSTALL_SECONDS)
    pins = {pin for repo, module in found if (pin := golangci_pin(repo, module))}
    wanted = {PINNED / pin: f"v{pin}" for pin in pins if built_with(str(PINNED / pin / "golangci-lint")) < newest}
    wanted |= {local / "bin": "latest"} if built_with("golangci-lint") < newest else {}
    go = shutil.which("go") or str(local / "bin/go")

    for folder, version in wanted.items():
        succeeds(["env", f"GOBIN={folder}", go, "install", f"{GOLANGCI_PACKAGE}@{version}"], INSTALL_SECONDS)

    for repo in sorted({repo for repo, _ in found}):
        sources = try_git(str(repo), "ls-files", "--cached", "--others", "--exclude-standard", "*.go").splitlines()
        warm = ["env", f"LINT_SECONDS={WARM_SECONDS}", sys.executable, pathlib.Path(__file__).with_name("go_lint.py")]
        succeeds([*warm, "lint", *sources], WARM_SECONDS + INSTALL_SECONDS, folder=repo)


def install_for(found: set[str]) -> None:
    steps = {".php": install_php_tools, ".py": install_ruff, ".go": install_go_tools}

    for suffix in [suffix for suffix in steps if suffix in found]:
        steps[suffix]()


if __name__ == "__main__":
    install_for(languages())
