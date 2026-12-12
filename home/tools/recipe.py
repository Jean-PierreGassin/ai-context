import pathlib
import re
import sys

from changes import SETTINGS, repository

MAXIMUM_LINES = 60
MAXIMUM_BYTES = 4000


def path_for(repo: str) -> pathlib.Path:
    return SETTINGS / "verify" / f"{repository(repo).replace('/', '-')}.md"


def read(repo: str) -> str:
    path = path_for(repo)

    return path.read_text() if path.is_file() else ""


def globs(text: str, kind: str) -> list[str]:
    line = re.search(rf"^[-*` ]*{kind} files:[` ]*(.+)$", text, re.MULTILINE | re.IGNORECASE)

    return [word.strip("`,") for word in line[1].split()] if line else []


def is_too_long(text: str) -> bool:
    return len(text.splitlines()) > MAXIMUM_LINES or len(text.encode()) > MAXIMUM_BYTES


def main(repo: str) -> int:
    text = read(repo)
    print(f"{path_for(repo)}\n\n{text or 'No recipe yet.'}")

    if is_too_long(text):
        print(f"Too long: cut it to {MAXIMUM_LINES} lines and {MAXIMUM_BYTES} bytes.")

    return 1 if not text or is_too_long(text) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
