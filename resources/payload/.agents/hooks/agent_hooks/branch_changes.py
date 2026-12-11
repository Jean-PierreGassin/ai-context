from __future__ import annotations

import hashlib
import os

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
    diff = repository.git_output(root, "diff", "--no-color", "--no-ext-diff", *added_lines.FIXED_PREFIXES, "-U0", "-M", base, "--", *paths) if base else ""

    if diff:
        return added_lines.parse_diff(diff).all

    path = os.path.join(root, file)

    return added_lines.between("", path).all if os.path.isfile(path) else []


def not_moved_on_branch(root: str, base: str, paired_last: str = "") -> dict[str, list[added_lines.AddedLine]]:
    diff = repository.git_output(root, "-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", *added_lines.FIXED_PREFIXES, "-U0", "-M", base)
    added, removed = added_lines.parse_files(diff)
    untracked = repository.git_fields(root, "ls-files", "-z", "--others", "--exclude-standard")

    for file in untracked:
        added[file] = added_lines.whole_file(os.path.join(root, file))

    pairing_order = sorted(added, key=lambda file: (file == paired_last, file))

    return {file: added_lines.without_moved(added[file], removed) for file in pairing_order}


def added_on_branch(root: str, base: str, files: list[str]) -> dict[str, list[added_lines.AddedLine]]:
    if not base or not files:
        return {file: added_since(root, base, file, "") for file in files}

    branch_lines = not_moved_on_branch(root, base)
    renames = renamed_from(root, base)

    return {file: branch_lines[file] if file in branch_lines else added_since(root, base, file, renames.get(file, "")) for file in files}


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
