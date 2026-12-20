import os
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


def is_stale(binary: str) -> bool:
    running = subprocess.run(
        [shutil.which("go") or "go", "env", "GOVERSION"],
        env=os.environ | {"GOTOOLCHAIN": "local"},
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    built = built_with(binary)

    return not built or built < as_number(re.findall(r"\d+", running))[:2]
