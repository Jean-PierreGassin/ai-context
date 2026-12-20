import http.client
import io
import pathlib
import re
import urllib.request
import zipfile

INSTALL_SECONDS = 300


def download(url: str, name: str) -> None:
    target = pathlib.Path.home() / ".local/bin" / name

    try:
        with urllib.request.urlopen(url, timeout=INSTALL_SECONDS) as response:
            binary = zipfile.ZipFile(io.BytesIO(response.read())).read(name)
    except (OSError, http.client.HTTPException, zipfile.BadZipFile, KeyError):
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f".{name}.partial")
    partial.write_bytes(binary)
    partial.chmod(0o755)
    partial.replace(target)


def latest_tflint() -> str | None:
    try:
        with urllib.request.urlopen(
            "https://github.com/terraform-linters/tflint/releases/latest", timeout=INSTALL_SECONDS
        ) as response:
            found = re.search(r"/tag/v(\d+\.\d+\.\d+)", response.url)
    except (OSError, http.client.HTTPException):
        return None

    return found and found[1]
