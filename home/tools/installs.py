import pathlib
import shutil
import subprocess
import sys

from changes import try_git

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


def install_rust_tools() -> None:
    rustup = shutil.which("rustup") or str(pathlib.Path.home() / ".cargo/bin/rustup")
    cargo = shutil.which("cargo") or str(pathlib.Path(rustup).with_name("cargo"))
    installer = "curl --proto =https -sSf https://sh.rustup.rs | sh -s -- -y -q --profile minimal"
    pins = ("rust-toolchain.toml", "rust-toolchain")
    pinned = [repo for repo in repositories() if any((repo / pin).is_file() for pin in pins)]

    if not pathlib.Path(rustup).is_file():
        succeeds(["sh", "-c", installer], INSTALL_SECONDS)

    for folder in pinned:
        succeeds([rustup, "toolchain", "install"], INSTALL_SECONDS, folder=folder)

    for folder in [None, *pinned]:
        if not succeeds([cargo, "clippy", "--version"], INSTALL_SECONDS, folder=folder):
            succeeds([rustup, "component", "add", "clippy"], INSTALL_SECONDS, folder=folder)

    for repo in [repo for repo in repositories() if (repo / "Cargo.toml").is_file()]:
        crates = try_git(str(repo), "ls-files", "--cached", "--others", "--exclude-standard", "*Cargo.toml").split()
        warm = [
            "env",
            f"LINT_SECONDS={WARM_SECONDS}",
            sys.executable,
            pathlib.Path(__file__).with_name("rust_lint.py"),
        ]

        for crate in sorted(crates, key=lambda crate: (repo / crate).with_name("src").joinpath("main.rs").exists()):
            succeeds([*warm, "clippy", crate], WARM_SECONDS + INSTALL_SECONDS, folder=repo)


def install_for(found: set[str]) -> None:
    steps = {".php": install_php_tools, ".py": install_ruff, ".rs": install_rust_tools}

    for suffix in sorted(found & steps.keys()):
        steps[suffix]()


if __name__ == "__main__":
    install_for(languages())
