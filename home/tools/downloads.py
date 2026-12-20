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


def latest_version(tool: str) -> str | None:
    pages = {
        "terraform": "https://checkpoint-api.hashicorp.com/v1/check/terraform",
        "tofu": "https://github.com/opentofu/opentofu/releases/latest",
        "tflint": "https://github.com/terraform-linters/tflint/releases/latest",
    }

    try:
        with urllib.request.urlopen(pages[tool], timeout=INSTALL_SECONDS) as response:
            page = response.url + response.read().decode(errors="replace")
    except (OSError, http.client.HTTPException):
        return None

    found = re.search(r"current_version\W+(\d+\.\d+\.\d+)|/tag/v(\d+\.\d+\.\d+)", page)

    return found and (found[1] or found[2])
