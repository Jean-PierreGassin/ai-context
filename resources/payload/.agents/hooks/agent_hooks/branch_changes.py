from __future__ import annotations

import hashlib
import os
from collections import Counter

from agent_hooks import added_lines, repository


def merge_base(root: str) -> str:
    base_ref = repository.git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "origin/main"

    return repository.git(root, "merge-base", base_ref, "HEAD")


def head(root: str) -> str:
    return repository.git(root, "rev-parse", "--verify", "-q", "HEAD")


def changed_since(root: str, base: str) -> list[str]:
    tracked = repository.git_fields(root, "diff", "-z", "--name-only", "--diff-filter=d", base) if base else []
    untracked = repository.git_fields(root, "ls-files", "-z", "--others", "--exclude-standard")

    return sorted(set(tracked + untracked))


def renamed_from(root: str, base: str) -> dict[str, str]:
    fields = iter(repository.git_fields(root, "diff", "-z", "--name-status", "-M", base) if base else [])
    renames = {}

    for status in fields:
        old_path = next(fields, "")

        if status.startswith("R"):
            renames[next(fields, "")] = old_path

    return renames


def added_since(root: str, base: str, file: str, old_path: str) -> list[added_lines.AddedLine]:
    paths = [old_path, file] if old_path else [file]
    diff = repository.git_output(root, "diff", "--no-color", "--no-ext-diff", "-U0", "-M", base, "--", *paths) if base else ""

    if diff:
        return added_lines.parse_diff(diff).all

    path = os.path.join(root, file)

    return added_lines.between("", path).all if os.path.isfile(path) else []


def removed_on_branch(root: str, base: str) -> Counter[str]:
    diff = repository.git_output(root, "diff", "--no-color", "--no-ext-diff", "-U0", "-M", base) if base else ""

    return Counter(added_lines.parse_diff(diff).removed)


def added_on_branch(root: str, base: str, files: list[str]) -> dict[str, list[added_lines.AddedLine]]:
    renames = renamed_from(root, base) if files else {}
    removed = removed_on_branch(root, base) if files else Counter()
    added = {file: added_since(root, base, file, renames.get(file, "")) for file in files}

    return {file: added_lines.without_moved(lines, removed) for file, lines in added.items()}


def session_files(root: str, base: str, baseline: str) -> list[str]:
    files = changed_since(root, base)

    if not baseline or baseline == base:
        return files

    changed_this_session = set(changed_since(root, baseline))

    return [file for file in files if file in changed_this_session]


def file_stamps(root: str, base: str) -> dict[str, str]:
    digests = {path: file_digest(os.path.join(root, path)) for path in changed_since(root, base or "HEAD")}

    return {path: digest for path, digest in digests.items() if digest}


def content_fingerprint(root: str) -> str:
    base = merge_base(root)
    stamps = [base, *(path + " " + digest for path, digest in file_stamps(root, base).items())]

    return hashlib.sha256("\0".join(stamps).encode()).hexdigest()


def file_digest(path: str) -> str:
    try:
        with open(path, "rb") as source:
            return hashlib.sha256(source.read()).hexdigest()
    except OSError:
        return ""
