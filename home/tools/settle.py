import contextlib
import json
import os
import pathlib
import re
import sys
import tempfile

import pane


def repository_of(path: pathlib.Path) -> pathlib.Path | None:
    return next((folder for folder in (path, *path.parents) if (folder / ".git").exists()), None)


def touched(event: dict) -> str:
    given = event.get("tool_input") or {}
    files = [str(given.get(name) or "") for name in ("file_path", "path")]
    words = re.split(r"[\s'\"=;|&()<>]+", str(given.get("command") or ""))

    for word in [*filter(None, [*files, *words]), "."]:
        path = pathlib.Path(os.path.abspath(os.path.join(event["cwd"], os.path.expanduser(word))))
        found = repository_of(path) if os.path.exists(path) else None

        if found and not str(found).startswith(f"{pathlib.Path.home()}/."):
            return str(found)

    return ""


def main() -> None:
    event = json.load(sys.stdin)
    settled = pathlib.Path(tempfile.gettempdir(), f"agent-settled-{event['session_id']}")

    if not pane.PANE or not (folder := touched(event)):
        return

    with contextlib.suppress(SystemExit, FileExistsError, pane.NoPaneError, LookupError, TypeError, ValueError):
        settled.touch(exist_ok=False)

        if "pane.py move" not in str(event["tool_input"]):
            pane.move(folder)


if __name__ == "__main__":
    main()
