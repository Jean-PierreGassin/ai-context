import os
import pathlib
import re
import shutil
import subprocess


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


def newest_go(modules: list[pathlib.Path]) -> tuple[int, ...]:
    oldest_buildable = (1, 21)
    wanted = [re.search(r"(?m)^go (\d+)\.(\d+)(?:\.(\d+))?", (module / "go.mod").read_text()) for module in modules]
    have = subprocess.run(
        [shutil.which("go") or "go", "env", "GOVERSION"],
        env=os.environ | {"GOTOOLCHAIN": "local"},
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    versions = [as_number(re.findall(r"\d+", have)), *(as_number(found.groups()) for found in wanted if found)]

    return max([*versions, oldest_buildable])[:2]
