#!/usr/bin/env python3
from __future__ import annotations

import argparse
import contextlib
import ctypes
import importlib.util
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from types import ModuleType

SCRIPTS_DIRECTORY = pathlib.Path(__file__).resolve().parent
PROVE_TESTS = SCRIPTS_DIRECTORY.parent.parent / "verify" / "scripts" / "prove-tests.py"
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
WHITESPACE = re.compile(r"\s+")
SHELL_SYNTAX = re.compile(r"[;&|<>`$()\n]")
REPRODUCTION_TIMEOUT_SECONDS = 600
CLONE_NOFOLLOW = 1
UNCLONABLE = "unverified: ignored folders cannot be cloned copy-on-write here"
GROUPS = {
    "introduced": "findings",
    "pre-existing": "not_caused_by_this_change",
    "improved": "improvements",
    "unverified": "unverified",
}
TEST_RUNNERS = {"pytest", "phpunit", "pest", "paratest", "vitest", "jest", "mocha", "rspec", "playwright"}
TEST_SUBCOMMAND_TOOLS = {"go", "cargo", "npm", "pnpm", "yarn", "bun", "deno", "dotnet", "mix", "composer"}
TEST_MODULES = {"pytest", "unittest"}
INTERPRETERS = {"python", "python3", "bash", "sh", "zsh", "node", "php", "ruby"}
COMMAND_WRAPPERS = (("npx",), ("pnpm", "exec"), ("bundle", "exec"), ("uv", "run"), ("poetry", "run"))


def load_sibling(name: str, path: pathlib.Path) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)

    return module


diff_context = load_sibling("diff_context", SCRIPTS_DIRECTORY / "diff-context.py")
prove_tests = load_sibling("prove_tests", PROVE_TESTS)


@dataclass(frozen=True)
class FileChange:
    base_path: str | None
    head_path: str | None
    added_lines: frozenset[int]


@dataclass
class ReviewRange:
    root: pathlib.Path
    merge_base: str
    head: str | None
    changes: list[FileChange] = field(default_factory=list)
    untracked: list[str] = field(default_factory=list)
    texts: dict[tuple[str, str], str] = field(default_factory=dict)

    def git(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return diff_context.git(self.root, *arguments)

    def text(self, side: str, path: str | None) -> str:
        if path is None:
            return ""

        if (side, path) not in self.texts:
            self.texts[side, path] = self.read(side, path)

        return self.texts[side, path]

    def read(self, side: str, path: str) -> str:
        if side == "head" and self.head is None:
            return read_file(self.root / path)

        revision = self.merge_base if side == "base" else self.head
        shown = self.git("show", f"{revision}:{path}")

        return shown.stdout if shown.returncode == 0 else ""

    def change_at(self, path: str) -> FileChange | None:
        return next((change for change in self.changes if path in (change.head_path, change.base_path)), None)


def read_file(path: pathlib.Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def head_arguments(review: ReviewRange) -> list[str]:
    return [review.merge_base] if review.head is None else [review.merge_base, review.head]


def renamed_paths(review: ReviewRange) -> dict[str, str | None]:
    fields = review.git("diff", "-M", "--name-status", "-z", *head_arguments(review)).stdout.split("\0")
    base_paths: dict[str, str | None] = {}
    index = 0

    while index < len(fields) - 1:
        status = fields[index]

        if status[:1] in ("R", "C"):
            base_paths[fields[index + 2]] = fields[index + 1]
            index += 3
            continue

        base_paths[fields[index + 1]] = None if status == "A" else fields[index + 1]
        index += 2

    return base_paths


def added_lines(review: ReviewRange) -> dict[str, set[int]]:
    patch = review.git("-c", "core.quotePath=false", "diff", "-M", "-U0", "--no-color", "--no-ext-diff", *head_arguments(review))
    lines: dict[str, set[int]] = {}
    current = None

    for row in patch.stdout.splitlines():
        if row.startswith("+++ "):
            current = row[len("+++ b/"):].rstrip("\t") if row.startswith("+++ b/") else None
            continue

        hunk = HUNK.match(row)

        if current and hunk:
            start, count = int(hunk[1]), int(hunk[2] or 1)
            lines.setdefault(current, set()).update(range(start, start + count))

    return lines


def collect_changes(review: ReviewRange) -> None:
    lines = added_lines(review)

    for head_path, base_path in renamed_paths(review).items():
        exists_at_head = bool(review.text("head", head_path)) or head_path in lines
        review.changes.append(FileChange(base_path, head_path if exists_at_head else None, frozenset(lines.get(head_path, ()))))

    if review.head is not None:
        return

    review.untracked = [path for path in review.git("ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0") if path]

    for path in review.untracked:
        line_count = len(review.text("head", path).splitlines())
        review.changes.append(FileChange(None, path, frozenset(range(1, line_count + 1))))


def normalise(text: str) -> str:
    return WHITESPACE.sub(" ", text).strip()


def occurrences(text: str, snippet: str) -> list[range]:
    wanted = [normalise(line) for line in snippet.splitlines() if normalise(line)]
    lines = [normalise(line) for line in text.splitlines()]

    if not wanted:
        return []

    return [
        range(start + 1, start + len(wanted) + 1)
        for start in range(len(lines) - len(wanted) + 1)
        if all(part in lines[start + offset] for offset, part in enumerate(wanted))
    ]


def cited_snippet(finding: dict, review: ReviewRange, path: str) -> str:
    if finding.get("snippet"):
        return finding["snippet"]

    lines = review.text("head", path).splitlines()
    line = int(finding.get("line") or 0)

    return lines[line - 1] if 0 < line <= len(lines) else ""


def classify(finding: dict, review: ReviewRange) -> tuple[str, dict]:
    path = relative_path(finding["file"], review.root)
    snippet = cited_snippet(finding, review, path)
    change = review.change_at(path)
    compared = review.changes if change else [*review.changes, FileChange(path, path, frozenset())]
    base_count = sum(len(occurrences(review.text("base", item.base_path), snippet)) for item in compared)
    head_count = sum(len(occurrences(review.text("head", item.head_path), snippet)) for item in compared)
    added = change.added_lines if change else frozenset()
    on_added_line = any(added.intersection(span) for span in occurrences(review.text("head", path), snippet))
    evidence = {"base_count": base_count, "head_count": head_count, "on_added_line": on_added_line}

    if base_count == 0 and head_count == 0:
        return "unverified", evidence

    if head_count < base_count:
        return "improved", evidence

    if on_added_line and head_count > base_count:
        return "introduced", evidence

    return "pre-existing", evidence


def relative_path(file: str, root: pathlib.Path) -> str:
    path = pathlib.Path(file)

    return str(path.resolve().relative_to(root)) if path.is_absolute() else str(path)


def without_wrapper(arguments: list[str]) -> list[str]:
    for wrapper in COMMAND_WRAPPERS:
        if tuple(arguments[:len(wrapper)]) == wrapper:
            return arguments[len(wrapper):]

    return arguments


def is_test_file_argument(argument: str) -> bool:
    path = pathlib.PurePosixPath(argument)

    return not path.is_absolute() and ".." not in path.parts and prove_tests.is_test_path(argument)


def is_test_command(command: str) -> bool:
    if SHELL_SYNTAX.search(command):
        return False

    arguments = without_wrapper(shlex.split(command))

    if not arguments or ".." in pathlib.PurePosixPath(arguments[0]).parts:
        return False

    program, rest = pathlib.PurePosixPath(arguments[0]).name, arguments[1:]

    if program in TEST_RUNNERS or is_test_file_argument(arguments[0]):
        return True

    if program in TEST_SUBCOMMAND_TOOLS:
        return rest[:1] == ["test"] or rest[:2] == ["run", "test"]

    if program not in INTERPRETERS:
        return False

    if rest[:1] == ["-m"]:
        return rest[1:2] != [] and rest[1] in TEST_MODULES

    return rest[:2] == ["artisan", "test"] or (rest != [] and is_test_file_argument(rest[0]))


def run_status(command: str, tree: pathlib.Path) -> int | None:
    try:
        completed = subprocess.run(
            shlex.split(command),
            cwd=tree,
            capture_output=True,
            timeout=REPRODUCTION_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    return completed.returncode


def reproduction_result(command: str, head_tree: pathlib.Path, base_tree: pathlib.Path) -> str:
    head_status = run_status(command, head_tree)

    if head_status is None:
        return "unverified: did not finish on head"

    if head_status == 0:
        return "unverified: passes on head"

    base_status = run_status(command, base_tree)

    if base_status == 0:
        return "passes on base"

    if base_status == head_status:
        return "fails on base too"

    return "unverified: fails differently on base"


def add_worktree(review: ReviewRange, tree: pathlib.Path, revision: str) -> None:
    review.git("worktree", "add", "--detach", "--quiet", str(tree), revision)


def clone_copy_on_write(source: pathlib.Path, target: pathlib.Path) -> bool:
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)

        return libc.clonefile(os.fsencode(source), os.fsencode(target), CLONE_NOFOLLOW) == 0

    completed = subprocess.run(["cp", "--reflink=always", "-RP", "--", str(source), str(target)], capture_output=True, check=False)

    return completed.returncode == 0


def clone_ignored_entries(review: ReviewRange, trees: list[pathlib.Path]) -> bool:
    ignored = review.git("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").stdout.split("\0")
    top_level = sorted(path.rstrip("/") for path in ignored if path and "/" not in path.rstrip("/"))
    targets = [(review.root / name, tree / name) for name in top_level for tree in trees if not os.path.lexists(tree / name)]

    return all(clone_copy_on_write(source, target) for source, target in targets)


def copy_untracked(review: ReviewRange, paths: list[str], tree: pathlib.Path) -> None:
    for path in paths:
        target = tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(review.root / path, target)


def check_out_into(tree: pathlib.Path, revision: str, paths: list[str]) -> None:
    if paths:
        diff_context.git(tree, "checkout", revision, "--", *paths)


@contextlib.contextmanager
def checkouts(review: ReviewRange) -> Iterator[tuple[pathlib.Path, pathlib.Path] | None]:
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="attribute-findings-"))
    head_tree, base_tree = scratch / "head", scratch / "base"
    head_reference = review.head or review.git("stash", "create").stdout.strip() or "HEAD"
    head_revision = review.git("rev-parse", "--verify", f"{head_reference}^{{commit}}").stdout.strip()
    head_tests = [change.head_path for change in review.changes if change.head_path and prove_tests.is_test_path(change.head_path)]
    tracked_tests = [path for path in head_tests if path not in review.untracked]
    untracked_tests = [path for path in head_tests if path in review.untracked]

    try:
        add_worktree(review, head_tree, head_revision)
        add_worktree(review, base_tree, review.merge_base)
        copy_untracked(review, review.untracked, head_tree)
        check_out_into(base_tree, head_revision, tracked_tests)
        copy_untracked(review, untracked_tests, base_tree)
        cloned = clone_ignored_entries(review, [head_tree, base_tree])
        yield (head_tree, base_tree) if cloned else None
    finally:
        for tree in (head_tree, base_tree):
            if tree.exists():
                review.git("worktree", "remove", "--force", str(tree))

        review.git("worktree", "prune")
        shutil.rmtree(scratch, ignore_errors=True)


def reproduce(findings: list[dict], review: ReviewRange) -> None:
    runnable = [finding for finding in findings if finding.get("reproduction")]

    for finding in runnable:
        if not is_test_command(finding["reproduction"]):
            finding["reproduction_result"] = "unverified: not a test command"

    safe = [finding for finding in runnable if "reproduction_result" not in finding]

    if not safe:
        return

    with checkouts(review) as trees:
        for finding in safe:
            finding["reproduction_result"] = reproduction_result(finding["reproduction"], *trees) if trees else UNCLONABLE


def attribute(findings: list[dict], review: ReviewRange) -> None:
    reproduce(findings, review)

    for finding in findings:
        finding["attribution"], finding["evidence"] = classify(finding, review)
        result = finding.get("reproduction_result")

        if result == "fails on base too" and finding["evidence"]["base_count"] > 0:
            finding["attribution"] = "pre-existing"
        elif result == "passes on base":
            finding["attribution"] = "introduced"


def read_findings(source: str) -> list[dict]:
    try:
        data = json.loads(source)
    except json.JSONDecodeError as error:
        raise SystemExit(f"attribute-findings: findings are not JSON: {error}")

    findings = data.get("findings", []) if isinstance(data, dict) else data
    incomplete = [finding for finding in findings if not isinstance(finding, dict) or not finding.get("file")]

    if not isinstance(findings, list) or incomplete:
        raise SystemExit("attribute-findings: expected a list of findings, each with a file")

    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sort review findings into introduced, pre-existing and improved by the diff range.")
    parser.add_argument("base", nargs="?", help="Base ref (defaults to the detected trunk)")
    parser.add_argument("--head", help="Head ref (defaults to the working tree, uncommitted and untracked files included)")
    parser.add_argument("--findings", type=argparse.FileType(), default=sys.stdin, help="Findings JSON file (defaults to stdin)")
    arguments = parser.parse_args(argv)

    root = pathlib.Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    base = arguments.base or diff_context.detect_base(root)
    merge_base = diff_context.git(root, "merge-base", base, arguments.head or "HEAD").stdout.strip()

    if not merge_base:
        raise SystemExit(f"attribute-findings: no merge base between {base} and {arguments.head or 'HEAD'}")

    findings = read_findings(arguments.findings.read())
    review = ReviewRange(root, merge_base, arguments.head)
    collect_changes(review)
    attribute(findings, review)

    report: dict[str, object] = {"base": base, "merge_base": merge_base, "head": arguments.head or "working tree"}
    report.update({group: [finding for finding in findings if GROUPS[finding["attribution"]] == group] for group in GROUPS.values()})
    print(json.dumps(report, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
