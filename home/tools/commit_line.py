import os
import shlex
import signal
import subprocess
import time

import devbox
import toolset

TIMED_OUT = "timed out before the commit deadline, so it checked nothing"


def run(
    command: str,
    root: str,
    files: list[str],
    deadline: float = 0,
    environment: dict | None = None,
    skips: list[str] | None = None,
) -> str:
    stop_seconds = 5
    argument_bytes = 100_000
    half = len(files) // 2
    filled = command.replace("$FILES", shlex.join(files))

    if len(filled.encode()) > argument_bytes and half:
        return "\n".join(
            filter(
                None, (run(command, root, part, deadline, environment, skips) for part in (files[:half], files[half:]))
            )
        )

    seconds = deadline - time.monotonic() if deadline else 0
    budget = {"LINT_SECONDS": str(max(round(seconds) - stop_seconds, 1))} if seconds else {}
    found = devbox.environment(root, f"{toolset.BIN}{os.pathsep}{os.environ.get('PATH', '')}")
    told = os.environ | found | (environment or {}) | budget
    pipe = subprocess.PIPE
    process = subprocess.Popen(
        filled, shell=True, cwd=root, env=told, stdout=pipe, stderr=pipe, text=True, start_new_session=True
    )

    try:
        stdout, stderr = process.communicate(timeout=seconds or None)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        return f"{command}\n{TIMED_OUT}"

    is_clean = process.returncode == 0
    (skips if skips is not None else []).extend(line for line in stderr.splitlines() if is_clean and " skipped" in line)

    return "" if is_clean else f"{command}\n{(stdout + stderr).strip()}"
