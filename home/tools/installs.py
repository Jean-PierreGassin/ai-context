import pathlib
import shutil
import subprocess

from changes import try_git
from go_install import is_stale
from go_project import GOLANGCI_PACKAGE, PINNED, golangci_pin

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
    listed = [try_git(str(repo), "ls-files", "--cached", "--others", "--exclude-standard") for repo in repositories()]

    return {pathlib.Path(name).suffix for text in listed for name in text.splitlines()}


def install_php_tools() -> None:
    has_tools = all(
        (pathlib.Path.home() / ".config/composer/vendor/bin" / name).is_file() for name in ("pint", "rector", "phpstan")
    )
    composer = ["composer", "global", "require", "-q", "--no-interaction", "laravel/pint", "rector/rector"]
    composer += ["phpstan/phpstan"]

    if shutil.which("php") and shutil.which("composer") and not has_tools:
        succeeds(composer, INSTALL_SECONDS)


def install_ruff() -> None:
    if shutil.which("uv") and not shutil.which("ruff"):
        succeeds(["uv", "tool", "install", "-q", "ruff"], INSTALL_SECONDS)


def install_go_tools() -> None:
    if not (go := shutil.which("go")):
        return

    found = [
        (repo, mod.parent) for repo in repositories() for glob in ("go.mod", "*/go.mod") for mod in repo.glob(glob)
    ]
    on_path = pathlib.Path(shutil.which("golangci-lint") or pathlib.Path.home() / ".local/bin/golangci-lint").parent
    pins = {pin for repo, module in found if (pin := golangci_pin(repo, module))}
    wanted = {PINNED / pin: f"v{pin}" for pin in pins if is_stale(str(PINNED / pin / "golangci-lint"))}
    wanted |= {on_path: "latest"} if is_stale("golangci-lint") else {}

    for folder, version in wanted.items():
        succeeds(["env", f"GOBIN={folder}", go, "install", f"{GOLANGCI_PACKAGE}@{version}"], INSTALL_SECONDS)


def install_for(found: set[str]) -> None:
    steps = {".php": install_php_tools, ".py": install_ruff, ".go": install_go_tools}

    for suffix in [suffix for suffix in steps if suffix in found]:
        steps[suffix]()


if __name__ == "__main__":
    install_for(languages())
