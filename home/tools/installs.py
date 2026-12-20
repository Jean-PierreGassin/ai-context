import pathlib
import platform
import re
import shutil
import subprocess
import sys

from changes import try_git
from downloads import INSTALL_SECONDS, download, latest_tflint
from go_install import is_stale
from go_project import GOLANGCI_PACKAGE, PINNED, golangci_pin
from shell_lint import is_shell_script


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
    git = ["ls-files", "--cached", "--others", "--exclude-standard"]
    listed = [(repo, name) for repo in repositories() for name in try_git(str(repo), *git).splitlines()]
    scripts = [(repo, name) for repo, name in listed if not pathlib.Path(name).suffix and (repo / name).is_file()]

    return {pathlib.Path(name).suffix for _, name in listed} | {".sh" for each in scripts if is_shell_script(*each)}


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


def install_shell_tools() -> None:
    missing = [tool for tool in ("shellcheck", "shfmt") if not shutil.which(tool)]
    apt = ["sudo", "-n", "apt-get", "install", "-y", "-qq", *missing]

    if missing and not succeeds(apt, INSTALL_SECONDS):
        succeeds(["sudo", "-n", "apt-get", "update", "-qq"], INSTALL_SECONDS) and succeeds(apt, INSTALL_SECONDS)


def install_terraform_tools() -> None:
    machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    release = "https://github.com/terraform-linters/tflint/releases/download/v{0}/tflint_{1}_{2}.zip"
    listed = {
        repo: try_git(str(repo), "ls-files", "--cached", "--others", "--exclude-standard", "*.tf", "*.tfvars")
        for repo in repositories()
    }
    repos = [repo for repo, names in listed.items() if names]
    ci = "\n".join(
        path.read_text(errors="replace")
        for repo in repos
        for path in repo.glob(".github/workflows/*")
        if path.is_file()
    )
    pin = re.search(r"\btflint_version:[ \t]*[\"']?v?(\d+\.\d+\.\d+)", ci)
    named = re.search(r"\btflint_version:[ \t]*\$\{\{ *env\.(\w+) *\}\}", ci)
    pin = pin or named and re.search(rf"\b{named[1]}:[ \t]*[\"']?v?(\d+\.\d+\.\d+)", ci)

    if not shutil.which("tflint") and (version := pin and pin[1] or latest_tflint()):
        download(release.format(version, sys.platform, machine), "tflint")

    tflint = shutil.which("tflint") or str(pathlib.Path.home() / ".local/bin/tflint")
    configs = [
        repo / name
        for repo in repos
        for name in try_git(
            str(repo), "ls-files", "--cached", "--others", "--exclude-standard", "*.tflint.hcl"
        ).splitlines()
    ]

    for config in [config for config in configs if re.search(r"^\s*source\s*=", config.read_text(), re.MULTILINE)]:
        succeeds([tflint, "--init", f"--config={config}"], INSTALL_SECONDS, folder=config.parent)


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
    steps = {".php": install_php_tools, ".py": install_ruff, ".tf": install_terraform_tools, ".go": install_go_tools}
    steps |= {".sh": install_shell_tools, ".bash": install_shell_tools, ".bats": install_shell_tools}

    for step in dict.fromkeys(steps[suffix] for suffix in sorted(found & steps.keys())):
        step()


if __name__ == "__main__":
    install_for(languages())
