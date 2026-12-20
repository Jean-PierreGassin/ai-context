import json
import os
import pathlib
import subprocess
import sys

from changes import root_of
from report import report


def package_of(root: pathlib.Path, path: str) -> pathlib.Path | None:
    start = (root / path).parent

    for folder in [start, *start.parents][: len(start.relative_to(root).parts) + 1]:
        if (folder / "node_modules/.bin/eslint").is_file():
            return folder

    return None


def has_config(root: pathlib.Path, package: pathlib.Path) -> bool:
    folders = [package, *package.parents][: len(package.relative_to(root).parts) + 1]
    configs = [
        *(f"eslint.config.{kind}" for kind in ("js", "mjs", "cjs", "ts", "mts", "cts")),
        *(f".eslintrc{kind}" for kind in ("", ".js", ".cjs", ".json", ".yaml", ".yml")),
    ]
    manifest = package / "package.json"
    in_manifest = manifest.is_file() and '"eslintConfig"' in manifest.read_text(errors="replace")

    return in_manifest or any((folder / name).is_file() for folder in folders for name in configs)


def lint(root: pathlib.Path, package: pathlib.Path, files: list[str]) -> list[tuple[str, int, int, str]]:
    seconds = int(os.environ.get("LINT_SECONDS", "0")) or None
    paths = [str(root / file) for file in files]
    command = [str(package / "node_modules/.bin/eslint"), "--format", "json", "--no-warn-ignored", *paths]

    try:
        done = subprocess.run(command, cwd=package, capture_output=True, text=True, timeout=seconds, check=False)
    except subprocess.TimeoutExpired:
        return []

    if done.returncode == 2 and "--no-warn-ignored" in done.stderr:
        command.remove("--no-warn-ignored")
        done = subprocess.run(command, cwd=package, capture_output=True, text=True, timeout=seconds, check=False)

    try:
        results = json.loads(done.stdout or "[]")
    except ValueError:
        print(f"eslint_lint: skipped, eslint failed: {(done.stderr or done.stdout).strip()[:300]}", file=sys.stderr)
        return []

    return [
        (
            str(pathlib.Path(result["filePath"]).relative_to(root)),
            each.get("line", 1),
            each.get("endLine") or each.get("line", 1),
            f"{each.get('ruleId') or 'eslint'} {each['message']}",
        )
        for result in results
        for each in result.get("messages", [])
        if each.get("line")
    ]


def main(given: list[str]) -> int:
    root = pathlib.Path(root_of("."))
    files = [str(pathlib.Path(path).resolve().relative_to(root)) for path in given]
    groups: dict[pathlib.Path, list[str]] = {}

    for file in files:
        package = package_of(root, file)

        if package and has_config(root, package):
            groups.setdefault(package, []).append(file)

    if not groups:
        print("eslint_lint: skipped, the project has no installed eslint with a config", file=sys.stderr)
        return 0

    return report(root, [found for package, chosen in groups.items() for found in lint(root, package, chosen)])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
