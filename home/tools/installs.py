import pathlib
import platform
import re
import shutil
import subprocess
import sys

from changes import try_git
from downloads import INSTALL_SECONDS, download, latest_version
from tf_formatter import formatter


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


def install_terraform_tools() -> None:
    machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    releases = {
        "terraform": "https://releases.hashicorp.com/terraform/{0}/terraform_{0}_{1}_{2}.zip",
        "tofu": "https://github.com/opentofu/opentofu/releases/download/v{0}/tofu_{0}_{1}_{2}.zip",
        "tflint": "https://github.com/terraform-linters/tflint/releases/download/v{0}/tflint_{1}_{2}.zip",
    }
    listed = [
        (
            repo,
            try_git(
                str(repo), "ls-files", "--cached", "--others", "--exclude-standard", "*.tf", "*.tfvars"
            ).splitlines(),
        )
        for repo in repositories()
    ]
    repos = [repo for repo, names in listed if names]
    folders = {(repo, str(pathlib.Path(name).parent)) for repo, names in listed for name in names}
    ci = "\n".join(
        path.read_text(errors="replace")
        for repo in repos
        for path in repo.glob(".github/workflows/*")
        if path.is_file()
    )
    pins = dict(re.findall(r"\b(terraform|tofu|tflint)_version:[ \t]*[\"']?v?(\d+\.\d+\.\d+)", ci))
    named = dict(re.findall(r"\b(terraform|tofu|tflint)_version:[ \t]*\$\{\{ *env\.(\w+) *\}\}", ci))
    pins |= {
        tool: set_to[1]
        for tool, name in named.items()
        if (set_to := re.search(rf"\b{name}:[ \t]*[\"']?v?(\d+\.\d+\.\d+)", ci))
    }
    wanted = {"tflint", *pins, *(tool for repo, folder in folders if (tool := formatter(repo, folder)))}

    for tool in sorted(tool for tool in wanted if not shutil.which(tool)):
        if version := pins.get(tool) or latest_version(tool):
            download(releases[tool].format(version, sys.platform, machine), tool)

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


def install_for(found: set[str]) -> None:
    steps = {".php": install_php_tools, ".py": install_ruff, ".tf": install_terraform_tools}

    for suffix in sorted(found & steps.keys()):
        steps[suffix]()


if __name__ == "__main__":
    install_for(languages())
