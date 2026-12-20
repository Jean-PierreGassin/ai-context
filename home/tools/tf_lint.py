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

from changes import rewritten_lines, root_of
from report import report


def formatter(root: pathlib.Path, folder: str) -> str | None:
    places = ["[Tt]askfile*.y*ml", "tasks/*.y*ml", "*akefile", "[Jj]ustfile", ".justfile", ".circleci/config.yml"]
    places += [".github/workflows/*.y*ml", ".pre-commit-config.y*ml", "*lefthook.y*ml", ".githooks/*", ".gitlab-ci.yml"]
    command = r"(?:\b(tofu|terraform)|\$[({](\w+)[)}]|\{\{ *\.(\w+) *\}\})(?:[ \t]+-\S+)*[ \t]+fmt\b"
    named = r"\b(tofu|terraform)[_-]fmt\b()()"

    for up in [root / folder, *(root / folder).parents][: len(pathlib.Path(folder).parts) + 1]:
        text = "\n".join(
            path.read_text(errors="replace") for glob in places for path in up.glob(glob) if path.is_file()
        )

        for runs in [*re.finditer(command, text), *re.finditer(named, text)]:
            variable = re.search(rf"\b{runs[2] or runs[3]}\b[ \t]*[:?]?[:=][ \t]*[\"']?(tofu|terraform)\b", text)

            if tool := runs[1] or variable and variable[1]:
                return "tofu" if re.search(r"--tf-path=\S*\btofu\b", text) else tool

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
    except OSError as error:
        raise SystemExit(f"tf_lint: tflint could not run: {error.strerror}") from None

    try:
        stdout, stderr = process.communicate(timeout=max(deadline - time.monotonic(), 0))
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return None

    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def tflint(root: pathlib.Path, files: list[str]) -> int:
    guard_seconds = float(os.environ.get("LINT_SECONDS", "30"))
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

        if verdict.get("errors"):
            raise SystemExit(f"tf_lint: tflint failed in {folder}: {verdict['errors'][0]['message'].strip()[:300]}")

        if not done:
            print(f"tf_lint: tflint skipped for {folder}: out of time", file=sys.stderr)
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
    found = []

    for path, tool in [(path, tool) for path in files if (tool := formatter(root, str(pathlib.Path(path).parent)))]:
        if not shutil.which(tool):
            raise SystemExit(f"tf_lint: {tool} is not installed here, so install the version the project pins")

        before = (root / path).read_text(errors="replace")
        ran = subprocess.run([tool, "fmt", "-no-color", "-"], input=before, capture_output=True, text=True, check=False)

        if ran.returncode:
            print(ran.stderr.strip().replace("<stdin>", path), file=sys.stderr)
            return ran.returncode

        found += [(path, n, n, f"{tool} fmt would reformat this line") for n in rewritten_lines(before, ran.stdout)]

    return report(root, found)


def main(arguments: list[str]) -> int:
    tool, *given = arguments or [""]
    root = pathlib.Path(root_of("."))
    files = [str((pathlib.Path(path).parent.resolve() / pathlib.Path(path).name).relative_to(root)) for path in given]

    if tool not in ("fmt", "tflint") or not files:
        raise SystemExit("usage: tf_lint.py fmt|tflint <files>")

    if tool == "tflint" and not shutil.which("tflint"):
        raise SystemExit("tf_lint: tflint is not installed, see github.com/terraform-linters/tflint")

    return fmt(root, files) if tool == "fmt" else tflint(root, files)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
