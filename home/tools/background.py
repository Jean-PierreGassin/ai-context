import pathlib
import subprocess


def keep_building(command: list[str], folder: pathlib.Path, environment: dict | None = None) -> None:
    subprocess.Popen(
        [
            "flock",
            "-n",
            f"/tmp/ai-context-{command[0]}{str(folder).replace('/', '-')}.lock",
            "timeout",
            "900",
            *command,
        ],
        cwd=folder,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
