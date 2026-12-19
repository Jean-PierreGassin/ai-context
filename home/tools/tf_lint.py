import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib

from changes import root_of
from lint import report


def formatter(root: pathlib.Path, folder: str) -> str | None:
    places = ["Taskfile*.y*ml", "tasks/*.y*ml", "Makefile", "justfile", ".github/workflows/*.y*ml"]
    places += [".pre-commit-config.yaml", "lefthook.y*ml", ".githooks/*", ".gitlab-ci.yml", ".circleci/config.yml"]
    command, named = r"\b(tofu|terraform)(?:[ \t]+-\S+)*[ \t]+fmt\b", r"\b(tofu|terraform)[_-]fmt\b"
    start = root / folder

    for up in [start, *start.parents][: len(start.relative_to(root).parts) + 1]:
        text = "\n".join(
            path.read_text(errors="replace") for glob in places for path in up.glob(glob) if path.is_file()
        )

        if runs := re.search(command, text) or re.search(named, text):
            return "tofu" if re.search(r"--tf-path=\S*\btofu\b", text) else runs[1]

    return None


def own_config(root: pathlib.Path, folder: str) -> pathlib.Path | None:
    start = root / folder
    ups = [start, *start.parents][: len(start.relative_to(root).parts) + 1]

    return next((up / ".tflint.hcl" for up in ups if (up / ".tflint.hcl").is_file()), None)


def my_config() -> pathlib.Path:
    layer = tomllib.loads(pathlib.Path(__file__).with_name("lint.toml").read_text())["tflint"]
    cache = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
    path = cache / "ai-context" / "tflint" / "tflint.hcl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'plugin "terraform" {{\n  enabled = true\n  preset  = "{layer["preset"]}"\n}}\n')

    return path


def in_last_commit(root: pathlib.Path, path: str) -> bool:
    found = subprocess.run(["git", "cat-file", "-e", f"HEAD:{path}"], cwd=root, capture_output=True, check=False)

    return found.returncode == 0


def run(command: list[str], root: pathlib.Path, deadline: float) -> subprocess.CompletedProcess | None:
    pipe = subprocess.PIPE

    try:
        process = subprocess.Popen(command, cwd=root, stdout=pipe, stderr=pipe, text=True, start_new_session=True)
    except OSError:
        return None

    try:
        stdout, stderr = process.communicate(timeout=max(deadline - time.monotonic(), 0))
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return None

    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def tflint(root: pathlib.Path, files: list[str]) -> int:
    guard_seconds = 30
    deadline, found, initialised = time.monotonic() + guard_seconds, [], set()

    for folder in sorted({str(pathlib.Path(path).parent) for path in files}):
        config = own_config(root, folder) or my_config()

        if config not in initialised and re.search(r"^\s*source\s*=", config.read_text(), re.MULTILINE):
            run(["tflint", "--init", f"--config={config}"], root, deadline)
            initialised.add(config)

        done = run(["tflint", f"--chdir={folder}", f"--config={config}", "--format=json"], root, deadline)

        try:
            verdict = json.loads(done.stdout) if done else {}
        except json.JSONDecodeError:
            verdict = {"errors": [{"message": done.stdout + done.stderr}]}

        if not done or verdict.get("errors"):
            note_length = 300
            why = verdict.get("errors", [{"message": "could not run or out of time"}])[0]["message"].strip()[
                :note_length
            ]
            print(f"tf_lint: tflint skipped for {folder}: {why}", file=sys.stderr)
            continue

        mine = [path for path in files if str(pathlib.Path(path).parent) == folder and (root / path).stat().st_size]
        first = min(mine, default="")
        is_new_module = not in_last_commit(root, "" if folder == "." else folder)
        found += [
            (first, 1, 1, text) if wide else (where["filename"], where["start"]["line"], where["start"]["line"], text)
            for each in verdict.get("issues", [])
            for where, text in [(each["range"], f"{each['rule']['name']} {each['message']}")]
            for wide in [where["end"] in ({"line": 1, "column": 1}, {"line": 0, "column": 0})]
            if is_new_module or not wide
        ]

    return report(root, [finding for finding in found if finding[0] in files])


def fmt(root: pathlib.Path, files: list[str]) -> int:
    groups: dict[str, list[str]] = {}
    failed = 0

    for path in files:
        if tool := formatter(root, str(pathlib.Path(path).parent)):
            groups.setdefault(tool, []).append(path)

    for tool, paths in groups.items():
        if not shutil.which(tool):
            print(f"tf_lint: {tool} fmt skipped, {tool} is not installed here yet", file=sys.stderr)
            continue

        done = subprocess.run([tool, "fmt", "-no-color", *paths], cwd=root, capture_output=True, text=True, check=False)
        print(done.stderr.strip(), file=sys.stderr) if done.returncode else None
        failed = failed or done.returncode

    return failed


def main(arguments: list[str]) -> int:
    tool, *given = arguments or [""]
    root = pathlib.Path(root_of("."))
    files = [str((pathlib.Path(path).parent.resolve() / pathlib.Path(path).name).relative_to(root)) for path in given]

    if tool not in ("fmt", "tflint") or not files:
        raise SystemExit("usage: tf_lint.py fmt|tflint <files>")

    if tool == "tflint" and not shutil.which("tflint"):
        print("tf_lint: tflint skipped, it is not installed here yet", file=sys.stderr)
        return 0

    return fmt(root, files) if tool == "fmt" else tflint(root, files)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
