import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import tomllib

from changes import rewritten_lines, root_of, try_git
from report import report
from tf_formatter import RELEASES, formatter
from tf_run import folder_verdict, run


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


def had_terraform(root: pathlib.Path, folder: str) -> bool:
    listed = try_git(str(root), "ls-tree", "--name-only", "HEAD", "--", f"{folder}/").splitlines()

    return any(name.endswith(".tf") for name in listed)


def tflint(root: pathlib.Path, files: list[str]) -> int:
    guard_seconds = float(os.environ.get("LINT_SECONDS", "30"))
    deadline, found, initialised = time.monotonic() + guard_seconds, [], set()

    for folder in sorted({str(pathlib.Path(path).parent) for path in files}):
        config = own_config(root, folder) or my_config()

        if config not in initialised and re.search(r"^\s*source\s*=", config.read_text(), re.MULTILINE):
            run(["tflint", "--init", f"--config={config}"], root, deadline)
            initialised.add(config)

        verdict = folder_verdict(root, folder, config, deadline, files)

        mine = [
            path
            for path in files
            if path.endswith(".tf") and str(pathlib.Path(path).parent) == folder and (root / path).stat().st_size
        ]
        first = min(mine, default="")
        is_new_module = not had_terraform(root, folder)
        found += [
            (first, 1, 1, text) if wide else (where["filename"], where["start"]["line"], where["start"]["line"], text)
            for each in verdict.get("issues", [])
            for where, text in [(each["range"], f"{each['rule']['name']} {each['message']}")]
            for wide in [where["end"] in ({"line": 1, "column": 1}, {"line": 0, "column": 0})]
            if is_new_module or not wide
        ]

    return report(root, [finding for finding in found if finding[0] in files])


def fmt(root: pathlib.Path, files: list[str]) -> int:
    found, deadline = [], time.monotonic() + float(os.environ.get("LINT_SECONDS", "30"))

    for path, tool in [(path, tool) for path in files if (tool := formatter(root, str(pathlib.Path(path).parent)))]:
        if not shutil.which(tool):
            raise SystemExit(
                f"tf_lint: {tool} is missing, so install the version the project uses from {RELEASES[tool]}"
            )

        before = (root / path).read_text(errors="replace")

        try:
            ran = subprocess.run(
                [tool, "fmt", "-no-color", "-"],
                input=before,
                capture_output=True,
                text=True,
                check=False,
                timeout=max(deadline - time.monotonic(), 0),
            )
        except OSError as error:
            raise SystemExit(f"tf_lint: {tool} could not run: {error.strerror}") from None
        except subprocess.TimeoutExpired:
            raise SystemExit(f"tf_lint: {tool} fmt ran out of time, so commit fewer files at once") from None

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
        raise SystemExit("tf_lint: tflint is missing, so run python3 ~/.agents/tools/eng.py tools")

    return fmt(root, files) if tool == "fmt" else tflint(root, files)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
