import fnmatch
import json
import pathlib
import re
import subprocess


def inside(path: pathlib.Path, patterns: list[str]) -> bool:
    return any(path.is_relative_to(pattern) or fnmatch.fnmatch(str(path), pattern) for pattern in patterns)


def phpstan_files(root: pathlib.Path, dump: list[str], files: list[str]) -> list[str]:
    dumped = subprocess.run(dump, cwd=root, capture_output=True, text=True, check=False).stdout

    try:
        parameters = json.loads(
            re.sub(r"\\(.)", lambda pair: pair[0] if pair[1] in '"\\/bfnrtu' else f"\\{pair[0]}", dumped)
        )
    except json.JSONDecodeError:
        return files

    excluded = [path for paths in (parameters.get("excludePaths") or {}).values() for path in paths]
    within = [path for path in files if inside(root / path, parameters.get("paths") or ["/"])]

    return [path for path in within if not inside(root / path, excluded)]
