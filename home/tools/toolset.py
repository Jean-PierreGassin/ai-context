import hashlib
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
SHARE = pathlib.Path(os.environ.get("XDG_DATA_HOME", pathlib.Path.home() / ".local/share")) / "ai-context"
BIN = SHARE / "bin"
MISE_VERSION = "2026.12.14"
MISE_SHA256 = {
    "linux-x64": "84f22ab67d913ff12e98d6275c0a5aa4d11bcfa6cd2e55deda364982575c336a",
    "linux-arm64": "ccb47c46a9e728ab2fb7943219d8ea42ab290084febd5fe090253d1a6484aba7",
    "macos-arm64": "7c6b84b0b74f7533a48f46bec110ec9166da7fd06c884a62e95e0233cab1bf7c",
    "macos-x64": "856f593295d412f8b611189b2247300f5c4a84668ca60e6974a16587b72610d1",
}


def target() -> str:
    machine = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(
        platform.machine().lower(), ""
    )

    return f"{'macos' if sys.platform == 'darwin' else 'linux'}-{machine}"


def digest(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def mise() -> pathlib.Path:
    binary, wanted = SHARE / "mise" / "bin" / "mise", MISE_SHA256.get(target(), "")

    if not wanted:
        raise SystemExit(f"eng tools: no pinned mise for {target()}")

    if digest(binary) == wanted:
        return binary

    url = f"https://github.com/jdx/mise/releases/download/v{MISE_VERSION}/mise-v{MISE_VERSION}-{target()}"
    download_seconds = 120
    partial = binary.with_name(".mise.partial")
    partial.parent.mkdir(parents=True, exist_ok=True)

    with urllib.request.urlopen(os.environ.get("ENG_MISE_URL", url), timeout=download_seconds) as response:
        partial.write_bytes(response.read())

    if digest(partial) != wanted:
        partial.unlink()
        raise SystemExit(
            f"eng tools: the mise download does not match its pinned checksum, so nothing was installed: {url}"
        )

    partial.chmod(0o755)
    partial.replace(binary)

    return binary


def environment() -> dict[str, str]:
    home = SHARE / "mise"
    folders = {
        "MISE_DATA_DIR": "data",
        "MISE_CACHE_DIR": "cache",
        "MISE_CONFIG_DIR": "config",
        "MISE_STATE_DIR": "state",
    }
    isolated = {name: str(home / folder) for name, folder in folders.items()}
    isolated |= {"MISE_GLOBAL_CONFIG_FILE": str(home / "config" / "none.toml"), "MISE_YES": "1"}

    return os.environ | isolated | {"MISE_TRUSTED_CONFIG_PATHS": str(home / "tools"), "MISE_LOCKED": "1"}


def link_tools(binary: pathlib.Path, folder: pathlib.Path, told: dict) -> list[str]:
    run = subprocess.run([binary, "bin-paths"], cwd=folder, env=told, capture_output=True, text=True, check=False)
    BIN.mkdir(parents=True, exist_ok=True)
    linked = []

    for place in map(pathlib.Path, run.stdout.split()):
        for found in [path for path in sorted(place.glob("*")) if path.is_file() and os.access(path, os.X_OK)]:
            name = found.name.removesuffix(".phar")
            (BIN / f".{name}").unlink(missing_ok=True)
            (BIN / f".{name}").symlink_to(found)
            (BIN / f".{name}").replace(BIN / name)
            linked.append(name)

    return linked


def install() -> str:
    started = time.monotonic()
    binary = mise()
    folder = SHARE / "mise" / "tools"
    folder.mkdir(parents=True, exist_ok=True)

    for name in ("mise.toml", "mise.lock"):
        shutil.copyfile(HERE / name, folder / name)

    told = environment()
    install_seconds = 600
    done = subprocess.run(
        [binary, "install", "--locked"],
        cwd=folder,
        env=told,
        capture_output=True,
        text=True,
        timeout=install_seconds,
        check=False,
    )

    if done.returncode:
        raise SystemExit(f"eng tools: mise install failed:\n{(done.stderr or done.stdout).strip()[-1500:]}")

    linked = link_tools(binary, folder, told)

    return f"installed {', '.join(linked)} into {BIN} in {time.monotonic() - started:.1f}s"


def installed_or_why() -> str:
    try:
        return install()
    except (SystemExit, OSError, subprocess.SubprocessError) as error:
        return f"the locked tools are not installed ({error}); run eng.py tools to try again"


if __name__ == "__main__":
    print(install())
