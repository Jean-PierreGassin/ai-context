import difflib
import json
import pathlib
import shutil
import subprocess
import sys
import tomllib

from changes import added_lines, last_commit, root_of
from untracked import written_lines


def ruff_config(root: pathlib.Path, path: str) -> pathlib.Path | None:
    for folder in [(root / path).parent, *(root / path).parent.parents]:
        names = [folder / name for name in (".ruff.toml", "ruff.toml", "pyproject.toml") if (folder / name).is_file()]
        found = [name for name in names if name.name != "pyproject.toml" or "[tool.ruff" in name.read_text()]

        if found or folder == root:
            return next(iter(found), None)

    return None


def project_ruff(config: pathlib.Path | None) -> dict:
    if not config or not config.is_file():
        return {}

    found = tomllib.loads(config.read_text())
    found = found.get("tool", {}).get("ruff", {}) if config.name == "pyproject.toml" else found
    own = found | found.get("lint", {})
    base = project_ruff(config.parent / pathlib.Path(own["extend"]).expanduser()) if "extend" in own else {}
    inherited = {} if "select" in own else base
    lists = {
        key: inherited.get(key, []) + own.get(key, []) for key in ("select", "extend-select", "ignore", "extend-ignore")
    }

    return base | own | lists


def covers(selector: str, code: str) -> bool:
    rest = code.removeprefix(selector)

    return selector == "ALL" or (code.startswith(selector) and (not rest or rest[0].isdigit() or selector == "PL"))


def ruff(project: dict) -> list[str]:
    layer = tomllib.loads(pathlib.Path(__file__).with_name("lint.toml").read_text())["ruff"]
    chosen = project.get("select", []) + project.get("extend-select", [])
    unchosen = [code for code in layer["ignore"] if not any(covers(own, code) for own in chosen)]
    ignored = project.get("ignore", []) + project.get("extend-ignore", [])
    kept = [code for code in layer["select"] if not any(covers(own, code) for own in ignored)]
    passed_back = [code for code in ignored if any(covers(own, code) for own in kept)]
    kept += [code for code in chosen if any(covers(own, code) and own != code for own in passed_back)]
    passed_back += unchosen
    options = ["check", "--force-exclude", "--output-format", "json"]
    options += ["--extend-select", ",".join(kept)] if kept else []
    options += ["--extend-ignore", ",".join(passed_back)] if passed_back else []

    return options + ([] if "line-length" in project else ["--line-length", str(layer["line-length"])])


def import_edit(each: dict) -> dict:
    return next(
        iter((each.get("fix") or {}).get("edits", [])),
        {"content": "", "location": each["location"], "end_location": each["end_location"]},
    )


def rows(found: dict) -> set[int]:
    last = found["location"]["row"]

    if found["code"] == "I001":
        last = max(found["end_location"]["row"], import_edit(found)["end_location"]["row"])

    return set(range(found["location"]["row"], last + 1))


def sorts_by_moving_added_lines(root: pathlib.Path, each: dict, changed: dict) -> bool:
    edit = import_edit(each)
    first, end = edit["location"]["row"], edit["end_location"]
    last = end["row"] - (end.get("column") == 1 and end["row"] > first)
    block = pathlib.Path(each["filename"]).read_text(errors="replace").splitlines()[first - 1 : last]
    added = changed.get(str(pathlib.Path(each["filename"]).relative_to(root)), {}).keys()
    content = edit["content"].splitlines()
    matcher = difflib.SequenceMatcher(None, block, content, autojunk=False)
    changes = [
        (first + i1, first + i2, content[j1:j2]) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"
    ]
    moved = {line for start, stop, _ in changes for line in block[start - first : stop - first]}

    return all(set(range(start, stop)) <= added for start, stop, _ in changes) and all(
        {start - 1, start} & added or (any(lines) and set(lines) - {""} <= moved)
        for start, stop, lines in changes
        if start == stop
    )


def main(arguments: list[str]) -> int:
    tool, *given = arguments or [""]
    root = pathlib.Path(root_of("."))
    files = [str(pathlib.Path(path).resolve().relative_to(root)) for path in given]

    if tool != "ruff" or not files:
        raise SystemExit("usage: lint.py ruff <files>")

    program = next((str(path) for path in [root / ".venv/bin/ruff"] if path.is_file()), shutil.which("ruff"))

    if not program:
        raise SystemExit("lint: ruff is not installed here; the orb setup installs it, or run uv tool install ruff")

    groups: dict[pathlib.Path | None, list[str]] = {}

    for path in files:
        groups.setdefault(ruff_config(root, path), []).append(path)

    reported = []

    for config, paths in groups.items():
        command = [program, *ruff(project_ruff(config)), *paths]
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)

        if "Required version" in done.stderr:
            raise SystemExit(f"lint: {done.stderr.strip().splitlines()[-1]}; install the ruff the project pins")

        if done.returncode > 1:
            print(done.stderr.strip(), file=sys.stderr)
            return done.returncode

        reported += json.loads(done.stdout)

    changed = added_lines(str(root), last_commit(str(root))) | written_lines(str(root))
    reported = [each for each in reported if each["code"] != "I001" or sorts_by_moving_added_lines(root, each, changed)]
    located = [(str(pathlib.Path(found["filename"]).relative_to(root)), found) for found in reported]
    findings = [
        f"{path}:{found['location']['row']}: {found['code'] or 'syntax'} {found['message']}"
        for path, found in located
        if found["code"] in (None, "invalid-syntax") or rows(found) & changed.get(path, {}).keys()
    ]
    print("\n".join(findings)) if findings else None

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
