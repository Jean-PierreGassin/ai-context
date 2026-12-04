#!/usr/bin/env python3
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

try:
    import yaml
except ImportError:
    raise SystemExit("review-gates: needs PyYAML (python3 -m pip install pyyaml)")

WORKFLOWS_DIR = ".github/workflows"


class StringScalarLoader(yaml.SafeLoader):
    yaml_implicit_resolvers = {
        first: [resolver for resolver in resolvers if resolver[0] != "tag:yaml.org,2002:bool"]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }


def git(repo_root: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo_root, check=True, capture_output=True, text=True).stdout


def default_branch(repo_root: pathlib.Path, base: str) -> str:
    result = subprocess.run(["git", "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"], cwd=repo_root, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else base


def detect_base(repo_root: pathlib.Path) -> str:
    for candidate in ("origin/main", "origin/master", "main", "master"):
        if subprocess.run(["git", "rev-parse", "--verify", "--quiet", candidate], cwd=repo_root, capture_output=True).returncode == 0:
            return candidate
    raise SystemExit("review-gates: could not detect target branch; pass <target-ref>")


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    regex = ""
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            regex += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            regex += ".*"
            i += 2
        elif char == "*":
            regex += "[^/]*"
            i += 1
        elif char in "?+":
            regex += char
            i += 1
        elif char == "[" and "]" in pattern[i + 1:]:
            end = pattern.index("]", i + 1)
            regex += "[" + pattern[i + 1:end].replace("\\", "\\\\") + "]"
            i = end + 1
        else:
            regex += re.escape(char)
            i += 1
    return re.compile(regex + r"\Z")


def filtered(files: list[str], patterns: list[str]) -> set[str]:
    kept: set[str] = set()
    for pattern in patterns:
        negate = pattern.startswith("!")
        regex = glob_to_regex(pattern[1:] if negate else pattern)
        for path in files:
            if regex.match(path):
                (kept.discard if negate else kept.add)(path)
    return kept


def triggering_files(files: list[str], event: object) -> set[str]:
    if not isinstance(event, dict):
        return set()
    if isinstance(event.get("paths"), list):
        return filtered(files, [str(p) for p in event["paths"]])
    if isinstance(event.get("paths-ignore"), list):
        ignored = filtered(files, [str(p) for p in event["paths-ignore"]])
        return {path for path in files if path not in ignored}
    return set()


def load_workflow(text: str | None) -> dict:
    if text is None:
        return {}
    try:
        document = yaml.load(text, Loader=StringScalarLoader)
    except yaml.YAMLError:
        return {}
    return document if isinstance(document, dict) else {}


def workflow_events(document: dict) -> dict:
    events = document.get("on")
    return events if isinstance(events, dict) else {}


def changed_files(repo_root: pathlib.Path, merge_base: str) -> tuple[list[str], int]:
    files: list[str] = []
    lines = 0
    records = git(repo_root, "diff", "--numstat", "--no-renames", "-z", merge_base).split("\0")
    for record in records:
        if not record:
            continue
        added, deleted, path = record.split("\t", 2)
        files.append(path)
        if added != "-":
            lines += int(added) + int(deleted)
    for path in git(repo_root, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if not path:
            continue
        files.append(path)
        try:
            lines += len((repo_root / path).read_text().splitlines())
        except (OSError, UnicodeDecodeError):
            pass
    return sorted(files), lines


def workflow_paths(repo_root: pathlib.Path, ref: str) -> list[str]:
    local = {p.relative_to(repo_root).as_posix() for p in (repo_root / WORKFLOWS_DIR).glob("*.y*ml")}
    listed = git(repo_root, "ls-tree", "-z", "--name-only", ref, f"{WORKFLOWS_DIR}/").split("\0")
    on_base = {path for path in listed if path.endswith((".yml", ".yaml"))}
    return sorted(local | on_base)


def read_at(repo_root: pathlib.Path, ref: str, path: str) -> str | None:
    result = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=repo_root, capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def read_local(repo_root: pathlib.Path, path: str) -> str | None:
    file = repo_root / path
    return file.read_text() if file.is_file() else None


def main(argv: list[str]) -> int:
    repo_root = pathlib.Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    base = argv[0] if argv else detect_base(repo_root)
    merge_base = git(repo_root, "merge-base", base, "HEAD").strip()
    files, lines = changed_files(repo_root, merge_base)

    default = default_branch(repo_root, base)
    gates = []
    for path in workflow_paths(repo_root, default):
        local = load_workflow(read_local(repo_root, path))
        on_default = load_workflow(read_at(repo_root, default, path))
        matched = triggering_files(files, workflow_events(local).get("pull_request"))
        matched |= triggering_files(files, workflow_events(on_default).get("pull_request_target"))
        if matched:
            name = local.get("name") or on_default.get("name")
            gates.append({"workflow": path, "name": name, "files": sorted(matched)})

    print(json.dumps({"base": base, "files_changed": len(files), "lines_changed": lines, "path_gates": gates}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
