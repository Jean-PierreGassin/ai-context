import fcntl
import os
import pathlib
import signal
import subprocess
import sys


def keep_building(command: list[str], folder: pathlib.Path, environment: dict | None = None) -> None:
    subprocess.Popen(
        [
            sys.executable,
            "-B",
            __file__,
            f"/tmp/ai-context-{command[0]}{str(folder).replace('/', '-')}.lock",
            "900",
            *command,
        ],
        cwd=folder,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def build_once(lock_path: str, seconds: str, *command: str) -> None:
    with pathlib.Path(lock_path).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            subprocess.run(command, timeout=float(seconds), check=False)
        except BlockingIOError:
            return
        except subprocess.TimeoutExpired:
            os.killpg(0, signal.SIGKILL)


if __name__ == "__main__":
    build_once(*sys.argv[1:])
