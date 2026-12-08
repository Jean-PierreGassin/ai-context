from __future__ import annotations

import os
import shutil
import subprocess

TIMEOUT_SECONDS = 3


def output(arguments: list[str], directory: str | None = None) -> str | None:
    if not shutil.which("gh"):
        return None

    try:
        completed = subprocess.run(
            ["gh", *arguments],
            cwd=directory,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    return completed.stdout if completed.returncode == 0 else None
