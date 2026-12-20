import http.client
import io
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request


def as_number(version: tuple) -> tuple[int, ...]:
    return tuple(int(part or 0) for part in version)


def built_with(binary: str) -> tuple[int, ...]:
    if not shutil.which(binary):
        return ()

    try:
        said = subprocess.run([binary, "version"], capture_output=True, text=True, check=False)
    except OSError:
        return ()

    return as_number(next(iter(re.findall(r"built with go(\d+)\.(\d+)", said.stdout + said.stderr)), ()))


def install_go(local: pathlib.Path, modules: list[pathlib.Path], seconds: int) -> tuple[int, ...]:
    machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    wanted = [re.search(r"(?m)^go (\d+)\.(\d+)(?:\.(\d+))?", (module / "go.mod").read_text()) for module in modules]
    versions = [found.groups() for found in wanted if found]
    newest = max([*versions, ("1", "21", "0")], key=as_number)
    go, asked = shutil.which("go"), {"env": os.environ | {"GOTOOLCHAIN": "local"}, "capture_output": True, "text": True}
    have = go and subprocess.run([go, "env", "GOVERSION"], check=False, **asked).stdout

    running = as_number(re.findall(r"\d+", have or ""))

    if not versions or running >= as_number(newest):
        return max(running, as_number(newest))[:2]

    url = f"https://go.dev/dl/go{newest[0]}.{newest[1]}.{newest[2] or 0}.{sys.platform}-{machine}.tar.gz"

    try:
        with urllib.request.urlopen(url, timeout=seconds) as response:
            download = response.read()

        shutil.rmtree(local / "share/go", ignore_errors=True)

        with tarfile.open(fileobj=io.BytesIO(download), mode="r:gz") as archive:
            archive.extractall(local / "share", filter="data")
    except (OSError, http.client.HTTPException, tarfile.TarError):
        return as_number(newest)[:2]

    (local / "bin").mkdir(parents=True, exist_ok=True)

    for tool in ("go", "gofmt"):
        (local / "bin" / tool).unlink(missing_ok=True)
        (local / "bin" / tool).symlink_to(local / "share/go/bin" / tool)

    return as_number(newest)[:2]
