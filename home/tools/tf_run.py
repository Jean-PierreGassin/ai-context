import json
import os
import pathlib
import re
import signal
import subprocess
import tempfile
import time


def run(command: list[str], root: pathlib.Path, deadline: float) -> subprocess.CompletedProcess | None:
    pipe = subprocess.PIPE

    try:
        process = subprocess.Popen(command, cwd=root, stdout=pipe, stderr=pipe, text=True, start_new_session=True)
    except OSError as error:
        raise SystemExit(f"tf_lint: tflint could not run: {error.strerror}") from None

    try:
        stdout, stderr = process.communicate(timeout=max(deadline - time.monotonic(), 0))
    except subprocess.TimeoutExpired:
        return None
    finally:
        os.killpg(process.pid, signal.SIGKILL) if process.poll() is None else None

    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def link_all(real: pathlib.Path, place: pathlib.Path, left_out: set[str]) -> None:
    for entry in [entry for entry in real.iterdir() if entry.name not in left_out]:
        (place / entry.name).symlink_to(entry)


def checked(
    root: pathlib.Path, folder: str, flags: list[str], deadline: float, left_out: set[str]
) -> subprocess.CompletedProcess | None:
    command = ["tflint", f"--chdir={folder}", *flags]

    if not left_out:
        return run(command, root, deadline)

    with tempfile.TemporaryDirectory(prefix="tf_lint-") as copy:
        real, place = root, pathlib.Path(copy)

        for part in pathlib.Path(folder).parts:
            link_all(real, place, {part})
            real, place = real / part, place / part
            place.mkdir()

        link_all(real, place, left_out)

        return run(command, pathlib.Path(copy), deadline)


def verdict_in(root: pathlib.Path, folder: str, flags: list[str], deadline: float, left_out: set[str]) -> dict:
    done = checked(root, folder, flags, deadline, left_out)

    if not done:
        raise SystemExit(f"tf_lint: tflint ran out of time in {folder}, so commit fewer folders at once")

    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError:
        return {"errors": [{"message": done.stdout + done.stderr}]}


def folder_verdict(root: pathlib.Path, folder: str, config: pathlib.Path, deadline: float, files: list[str]) -> dict:
    flags, left_out = [f"--config={config}", "--format=json"], set()
    names = [pathlib.Path(path).name for path in files if str(pathlib.Path(path).parent) == folder]
    flags += [
        f"--var-file={name}" for name in names if re.fullmatch(r"(?!terraform\.tfvars$).*(?<!\.auto)\.tfvars", name)
    ]

    while True:
        verdict = verdict_in(root, folder, flags, deadline, left_out)
        named = [(each, each.get("range", {}).get("filename")) for each in verdict.get("errors", [])]
        ours = [each for each, name in named if not name or name in files]

        if ours:
            where = ours[0].get("range") or {}
            place = f"{where.get('filename')}:{where.get('start', {}).get('line', 1)}: " * bool(where.get("filename"))
            said = ": ".join(filter(None, (ours[0].get(key, "").strip() for key in ("summary", "message"))))
            raise SystemExit(f"tf_lint: tflint failed in {folder}: {place}{said[:300]}")

        if not named:
            return verdict

        here = {pathlib.Path(name).name for _, name in named if str(pathlib.Path(name).parent) == folder}
        elsewhere = len(here) < len(named) and "--call-module-type=none" not in flags

        if not (here - left_out or elsewhere):
            raise SystemExit(f"tf_lint: tflint could not check {folder}, because {named[0][1]} is broken")

        left_out |= here
        flags += ["--call-module-type=none"] if elsewhere else []
