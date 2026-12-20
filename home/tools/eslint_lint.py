import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor

from changes import root_of
from commit_line import TIMED_OUT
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


def personal_config(root: pathlib.Path, package: pathlib.Path) -> pathlib.Path | None:
    folders = [package, *package.parents][: len(package.relative_to(root).parts) + 1]
    kinds = ("js", "mjs", "cjs", "ts", "mts", "cts")
    found = next(
        (
            folder / f"eslint.config.{kind}"
            for folder in folders
            for kind in kinds
            if (folder / f"eslint.config.{kind}").is_file()
        ),
        None,
    )

    if not found:
        return None

    mine = tomllib.loads(pathlib.Path(__file__).with_name("lint.toml").read_text())["eslint"]["rules"]
    digest_length = 16
    cache = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache"))
    folder = cache / "ai-context" / "eslint" / hashlib.sha256(str(found).encode()).hexdigest()[:digest_length]
    folder.mkdir(parents=True, exist_ok=True)
    text = """const mine = MINE
const exported = (await import(PROJECT)).default
const list = [await exported].flat(Infinity)
const loaded = new Set(list.flatMap((entry) => Object.keys(entry?.plugins ?? {})))
const isOff = (value) => ['off', 0].includes([value].flat()[0])
const off = new Set(list.flatMap((entry) => Object.keys(entry?.rules ?? {}).filter((name) => isOff(entry.rules[name]))))
const usable = Object.entries(mine).filter(([name]) => !off.has(name) && (!name.includes('/') || loaded.has(name.slice(0, name.lastIndexOf('/')))))
export default [...list.map(({ rules, ...rest }) => rest), { files: ['**/*.{ts,tsx,js,jsx,mjs,cjs,vue}'], rules: Object.fromEntries(usable) }]
""".replace("MINE", json.dumps(mine)).replace("PROJECT", json.dumps(found.as_uri()))
    (folder / "eslint.config.mjs").write_text(text)

    return folder / "eslint.config.mjs"


def lint(
    root: pathlib.Path, package: pathlib.Path, files: list[str], mine: pathlib.Path | None = None
) -> list[tuple[str, int, int, str]]:
    seconds = int(os.environ.get("LINT_SECONDS", "0")) or None
    paths = [str(root / file) for file in files]
    command = [str(package / "node_modules/.bin/eslint"), "--format", "json", "--no-warn-ignored", *paths]
    command[1:1] = ["--config", str(mine)] if mine else []
    command[1:1] = ["--fix"] if os.environ.get("AI_CONTEXT_ESLINT_FIX") and not mine else []

    try:
        done = subprocess.run(command, cwd=package, capture_output=True, text=True, timeout=seconds, check=False)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"eslint_lint: eslint {TIMED_OUT}") from None

    if done.returncode == 2 and "--no-warn-ignored" in done.stderr:
        command.remove("--no-warn-ignored")
        done = subprocess.run(command, cwd=package, capture_output=True, text=True, timeout=seconds, check=False)

    try:
        results = json.loads(done.stdout) if done.returncode in (0, 1) else None
    except ValueError:
        results = None

    if results is None:
        hint = " (run nuxi prepare to generate .nuxt)" if ".nuxt/" in done.stderr else ""
        longest_reason = 300
        said = " ".join((done.stderr or done.stdout).split())[:longest_reason]
        print(f"eslint_lint: skipped, eslint failed{hint}: {said}", file=sys.stderr)
        return []

    return [
        (
            str(pathlib.Path(result["filePath"]).relative_to(root)),
            each.get("line", 1),
            each.get("endLine") or each.get("line", 1),
            f"{each.get('ruleId') or 'eslint'} {each['message']}{' (yours)' if mine else ''}",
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

    runs = [(package, chosen, None) for package, chosen in groups.items()]
    runs += [(package, chosen, mine) for package, chosen in groups.items() if (mine := personal_config(root, package))]

    fixing = [run for run in runs if run[2] is None] if os.environ.get("AI_CONTEXT_ESLINT_FIX") else []
    found = [each for run in fixing for each in lint(root, *run)]

    with ThreadPoolExecutor() as pool:
        rest = [run for run in runs if run not in fixing]
        found += [each for done in pool.map(lambda run: lint(root, *run), rest) for each in done]

    return report(root, found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
