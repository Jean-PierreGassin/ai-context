import os
import pathlib
import shutil
import subprocess
import tempfile

import policy
import toolset
from changes import rewritten_lines
from commit_line import run


def nearest(root: pathlib.Path, path: str, name: str) -> pathlib.Path:
    start = (root / path).parent
    folders = [start, *start.parents][: len(start.relative_to(root).parts) + 1]

    return next((folder / name for folder in folders if (folder / name).is_file()), root / name)


def project_formatter(root: pathlib.Path, path: str) -> list[str]:
    suffix = pathlib.Path(path).suffix
    tools = f"{toolset.BIN}{os.pathsep}{os.environ.get('PATH', '')}"
    ruff = nearest(root, path, ".venv/bin/ruff")
    found = {
        ".php": [nearest(root, path, "vendor/bin/pint"), f"--stdin-filename={path}", "-"],
        ".py": [
            ruff if ruff.is_file() else shutil.which("ruff", path=tools) or "",
            "format",
            "--stdin-filename",
            path,
            "-",
        ],
        ".go": [shutil.which("gofmt") or ""],
        ".rs": [shutil.which("rustfmt") or "", "--emit", "stdout"],
        ".tf": [shutil.which("terraform") or shutil.which("tofu") or "", "fmt", "-"],
    }.get(suffix, [])
    prettier = [nearest(root, path, "node_modules/.bin/prettier"), "--stdin-filepath", str(root / path)]

    if suffix in (".ts", ".tsx", ".js", ".jsx", ".vue", ".css", ".scss", ".json", ".md"):
        found = prettier

    return [str(word) for word in found] if found and pathlib.Path(found[0]).is_file() else []


def mine(root: pathlib.Path, path: str, commands: list[str]) -> str:
    with tempfile.TemporaryDirectory() as folder:
        copy = pathlib.Path(folder) / path
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / path, copy)

        for command in commands:
            run(command, folder, [path])

        return copy.read_text(errors="replace")


def theirs(root: pathlib.Path, path: str, text: str) -> str | None:
    format_seconds = 30
    command = project_formatter(root, path)

    if not command:
        return None

    try:
        done = subprocess.run(
            command,
            cwd=root / path.rpartition("/")[0] if "/" in path else root,
            input=text,
            capture_output=True,
            text=True,
            timeout=format_seconds,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    return done.stdout if done.returncode == 0 and done.stdout else None


def verdict(root: pathlib.Path, path: str, commands: list[str], added: set[int]) -> str:
    before = (root / path).read_text(errors="replace")
    after = mine(root, path, commands)
    lines = sorted(rewritten_lines(before, after) & added)

    if not lines:
        return ""

    where = f"{path}:{lines[0]}" + (f" and {len(lines) - 1} more lines" if len(lines) > 1 else "")

    if not policy.project_formats(str(root), path):
        return f"your formatter would reformat {where}; run eng.py fix"

    back = theirs(root, path, after)
    outcome = {
        None: "the project's formatter could not run here, so this only shows where yours differs",
        before: "the project's formatter undoes it, so the two disagree; the project's wins",
        after: "the project's formatter keeps it, so they agree, but layout is the project's call",
    }.get(back, "the project's formatter undoes part of it; the project's wins")

    return f"round trip: your formatter would change {where}, and {outcome}"


def verdicts(root: str, plan: list[tuple[str, list[str]]], lines: dict[str, dict[int, str]]) -> list[tuple[str, str]]:
    commands: dict[str, list[str]] = {}

    for command, paths in plan:
        for path in paths:
            commands.setdefault(path, []).append(command)

    found = [
        (path, verdict(pathlib.Path(root), path, each, set(lines.get(path, {})))) for path, each in commands.items()
    ]

    return [("round-trip" if policy.project_formats(root, path) else "format", text) for path, text in found if text]
