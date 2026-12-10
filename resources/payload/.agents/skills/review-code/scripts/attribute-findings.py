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
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
DIFF_OPTIONS = ("-M", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
CONTEXT_LINES = 3
WHITESPACE = re.compile(r"\s+")
SHELL_SYNTAX = re.compile(r"[;&|<>`$()\n]")
FAILURE_LINE = re.compile(r"\b(FAIL(ED|URE)?|ERROR|Error|Exception|[Aa]ssert\w*|not ok)\b|✕|×")
LOAD_ERROR = re.compile(
    r"ModuleNotFoundError|ImportError|No module named|Cannot find module|Could not open input file|No such file|not found|collection error|Failed to resolve import",
    re.IGNORECASE,
)
HEAD_LOAD_ERROR = re.compile(
    r"ModuleNotFoundError|ImportError|ERROR collecting|No tests ran|Could not open input file|Cannot find module",
    re.IGNORECASE,
)
DURATION = re.compile(r"\b\d+(\.\d+)?\s*(ms|s|sec|seconds)\b")
ADDRESS = re.compile(r"0x[0-9a-fA-F]+")
REPRODUCTION_TIMEOUT_SECONDS = 600
SCRATCH_DIRECTORY = "attribution-tmp"
CLONE_NOFOLLOW = 1
UNCLONABLE = "unverified: ignored folders cannot be cloned copy-on-write here"
UNWRITABLE = "unverified: no writable folder next to the checkout"
GROUPS = {
    "introduced": "findings",
    "pre-existing": "not_caused_by_this_change",
    "improved": "improvements",
    "unverified": "unverified",
    "unattributed": "unattributed",
}
NEAR_LINES = 3
MEANINGFUL_SNIPPET_CHARACTERS = 12
NO_CODE_EVIDENCE = "no code evidence"
RULE_SOURCE_NOT_CITED = "rule source not cited"
GOAL_SOURCE = "goal"
SET_ASIDE_KEYWORD = "set-aside"
RULE_SOURCE = re.compile(r"^(?P<path>.+):(?P<line>\d+)$")
REPRODUCED_ON_HEAD = frozenset({
    "passes on base",
    "fails on base too",
    "unverified: base could not load the test",
    "unverified: test file is new on this branch",
    "unverified: fails differently on base",
})
THREAD_VERDICTS = ("holds", "fixed", "answered")
NAME_VERDICTS = ("fits", "raised")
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


@dataclass
class FileDiff:
    added: set[int] = field(default_factory=set)
    removed: list[str] = field(default_factory=list)
    regions: list[range] = field(default_factory=list)


@dataclass(frozen=True)
class FileChange:
    base_path: str | None
    head_path: str | None
    diff: FileDiff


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


@dataclass(frozen=True)
class Checkouts:
    head_tree: pathlib.Path
    base_tree: pathlib.Path
    head_only_tests: list[str]


@dataclass(frozen=True)
class Run:
    status: int | None
    output: str


def read_file(path: pathlib.Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def head_arguments(review: ReviewRange) -> list[str]:
    return [review.merge_base] if review.head is None else [review.merge_base, review.head]


def changed_paths(review: ReviewRange) -> list[tuple[str | None, str | None]]:
    fields = review.git("diff", *DIFF_OPTIONS, "--name-status", "-z", *head_arguments(review)).stdout.split("\0")
    paths: list[tuple[str | None, str | None]] = []
    index = 0

    while index < len(fields) - 1:
        status = fields[index][:1]

        if status in ("R", "C"):
            paths.append((fields[index + 1], fields[index + 2]))
            index += 3
            continue

        path = fields[index + 1]
        paths.append((None if status == "A" else path, None if status == "D" else path))
        index += 2

    return paths


def header_path(row: str, prefix: str) -> str | None:
    return row[len(prefix):].rstrip("\t") if row.startswith(prefix) else None


def add_hunk(diff: FileDiff, start: int, count: int) -> None:
    diff.added.update(range(start, start + count))
    diff.regions.append(range(max(1, start - CONTEXT_LINES), start + max(count, 1) + CONTEXT_LINES))


def parse_patch(patch: str) -> dict[str, FileDiff]:
    diffs: dict[str, FileDiff] = {}
    base_path, current = None, None

    for row in patch.splitlines():
        hunk = HUNK.match(row)

        if row.startswith("diff --git "):
            base_path, current = None, None
        elif current is None and row.startswith("--- "):
            base_path = header_path(row, "--- a/")
        elif current is None and row.startswith("+++ "):
            current = diffs.setdefault(header_path(row, "+++ b/") or base_path or "", FileDiff())
        elif current is not None and hunk:
            add_hunk(current, int(hunk[1]), int(hunk[2] or 1))
        elif current is not None and row.startswith("-"):
            current.removed.append(row[1:])

    return diffs


def collect_changes(review: ReviewRange) -> None:
    patch = review.git("-c", "core.quotePath=false", "diff", *DIFF_OPTIONS, "-U0", *head_arguments(review)).stdout
    diffs = parse_patch(patch)

    for base_path, head_path in changed_paths(review):
        diff = diffs.get(head_path or "") or diffs.get(base_path or "") or FileDiff()
        review.changes.append(FileChange(base_path, head_path, diff))

    if review.head is not None:
        return

    review.untracked = [path for path in review.git("ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0") if path]

    for path in review.untracked:
        diff = FileDiff()
        add_hunk(diff, 1, len(review.text("head", path).splitlines()))
        review.changes.append(FileChange(None, path, diff))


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


def cited_line(finding: dict) -> int | None:
    line = finding.get("line")

    return None if line in (None, "") else int(line)


def cited_snippet(finding: dict, head_text: str, line: int | None) -> str:
    snippet = finding.get("snippet") or ""

    if not isinstance(snippet, str):
        raise TypeError("snippet is not text")

    lines = head_text.splitlines()

    return snippet or (lines[line - 1] if line and 0 < line <= len(lines) else "")


def cited_spans(spans: list[range], line: int | None) -> list[range]:
    matching = [span for span in spans if line in span]
    cited = [range(line, line + 1)] if line else []

    return (matching or spans) + cited


def overlaps(first: range, second: range) -> bool:
    return first.start < second.stop and second.start < first.stop


def evidence_for(finding: dict, review: ReviewRange) -> dict[str, object]:
    path = relative_path(finding["file"], review.root)
    line = cited_line(finding)
    change = review.change_at(path)
    diff = change.diff if change else FileDiff()
    head_text = review.text("head", change.head_path if change else path)
    snippet = cited_snippet(finding, head_text, line)
    head_spans = occurrences(head_text, snippet)
    spans = cited_spans(head_spans, line)

    return {
        "base_count": len(occurrences(review.text("base", change.base_path if change else path), snippet)),
        "head_count": len(head_spans),
        "on_added_line": any(diff.added.intersection(span) for span in head_spans + spans),
        "near_change": any(overlaps(region, span) for region in diff.regions for span in spans),
        "removed_by_change": not head_spans and bool(snippet) and bool(occurrences("\n".join(diff.removed), snippet)),
    }


def decide(evidence: dict[str, object]) -> str:
    if evidence["on_added_line"] or evidence["near_change"] or evidence["removed_by_change"]:
        return "introduced"

    if evidence["base_count"] == 0 and evidence["head_count"] == 0:
        return "unverified"

    if evidence["head_count"] < evidence["base_count"]:
        return "improved"

    if evidence["head_count"] > evidence["base_count"]:
        return "introduced"

    return "pre-existing"


def classify(finding: dict, review: ReviewRange) -> tuple[str, dict[str, object]]:
    if finding.get("file") in (None, ""):
        return "introduced", {"reason": "not tied to a file"}

    evidence = evidence_for(finding, review)

    return decide(evidence), evidence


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

    return argument != "" and not path.is_absolute() and ".." not in path.parts and prove_tests.is_test_path(argument)


def is_test_command(command: object) -> bool:
    if not isinstance(command, str) or SHELL_SYNTAX.search(command):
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


def run_reproduction(command: str, tree: pathlib.Path) -> Run:
    try:
        completed = subprocess.run(
            shlex.split(command),
            cwd=tree,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=REPRODUCTION_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Run(None, "")
    except OSError as error:
        return Run(None, str(error))

    return Run(completed.returncode, completed.stdout + completed.stderr)


def failure_signature(run: Run, tree: pathlib.Path) -> frozenset[str]:
    output = run.output.replace(str(tree.resolve()), "<tree>").replace(str(tree), "<tree>")
    failure_lines = [line for line in output.splitlines() if FAILURE_LINE.search(line)]

    return frozenset(normalise(ADDRESS.sub("<address>", DURATION.sub("<time>", line))) for line in failure_lines)


def is_inside_tree(path: str) -> bool:
    candidate = pathlib.PurePosixPath(path)

    return not candidate.is_absolute() and ".." not in candidate.parts


def named_paths(command: str, head_tree: pathlib.Path) -> list[str]:
    named = []

    for index, argument in enumerate(shlex.split(command)):
        path = argument.split("::", 1)[0].rstrip("/") or "."
        target = head_tree / path
        is_named_test = target.is_file() and prove_tests.is_test_path(path)

        if is_inside_tree(path) and (is_named_test or (index > 0 and target.is_dir())):
            named.append(path)

    return named


def runs_head_only_tests(command: str, checkouts: Checkouts) -> bool:
    named = named_paths(command, checkouts.head_tree)

    if not named:
        return bool(checkouts.head_only_tests)

    return any(pathlib.PurePosixPath(test).is_relative_to(path) for test in checkouts.head_only_tests for path in named)


def compare_failures(command: str, head: Run, base: Run, checkouts: Checkouts) -> str:
    if base.status is None or LOAD_ERROR.search(base.output):
        return "unverified: base could not load the test"

    if runs_head_only_tests(command, checkouts):
        return "unverified: test file is new on this branch"

    head_signature = failure_signature(head, checkouts.head_tree)

    if head_signature and head_signature == failure_signature(base, checkouts.base_tree):
        return "fails on base too"

    return "unverified: fails differently on base"


def reproduction_result(command: str, checkouts: Checkouts) -> str:
    head = run_reproduction(command, checkouts.head_tree)

    if head.status is None:
        return "unverified: did not run on head"

    if head.status == 0:
        return "unverified: passes on head"

    if HEAD_LOAD_ERROR.search(head.output):
        return "unverified: head could not load the test"

    base = run_reproduction(command, checkouts.base_tree)

    if base.status == 0:
        return "passes on base"

    return compare_failures(command, head, base, checkouts)


def add_worktree(review: ReviewRange, tree: pathlib.Path, revision: str) -> None:
    review.git("worktree", "add", "--detach", "--quiet", str(tree), revision)


def clone_copy_on_write(source: pathlib.Path, target: pathlib.Path) -> bool:
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)

        return libc.clonefile(os.fsencode(source), os.fsencode(target), CLONE_NOFOLLOW) == 0

    completed = subprocess.run(["cp", "--reflink=always", "-RP", "--", str(source), str(target)], capture_output=True, check=False)

    return completed.returncode == 0


def clone_ignored_entries(review: ReviewRange, trees: list[pathlib.Path]) -> bool:
    listing = review.git("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").stdout.split("\0")
    ignored = [path.rstrip("/") for path in listing if path]
    targets = [
        (review.root / path, tree / path)
        for path in ignored
        for tree in trees
        if (tree / path).parent.is_dir() and not os.path.lexists(tree / path)
    ]

    return all(clone_copy_on_write(source, target) for source, target in targets)


def copy_untracked(review: ReviewRange, paths: list[str], tree: pathlib.Path) -> None:
    for path in paths:
        target = tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(review.root / path, target)


def check_out_into(tree: pathlib.Path, revision: str, paths: list[str]) -> None:
    if paths:
        diff_context.git(tree, "checkout", revision, "--", *paths)


def scratch_root(review: ReviewRange) -> pathlib.Path:
    return review.root.parent / f".{review.root.name}.{SCRATCH_DIRECTORY}"


def owner_is_running(name: str) -> bool:
    process_id = name.split("-", 1)[0]

    if not process_id.isdigit():
        return False

    try:
        os.kill(int(process_id), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

    return True


def remove_if_empty(directory: pathlib.Path) -> None:
    with contextlib.suppress(OSError):
        directory.rmdir()


def clear_stale_scratch(review: ReviewRange) -> None:
    root = scratch_root(review)

    if not root.is_dir():
        return

    stale = [entry for entry in root.iterdir() if not owner_is_running(entry.name)]

    for entry in stale:
        shutil.rmtree(entry, ignore_errors=True)

    if stale:
        review.git("worktree", "prune")

    remove_if_empty(root)


def prepare_trees(review: ReviewRange, head_tree: pathlib.Path, base_tree: pathlib.Path) -> Checkouts | None:
    head_reference = review.head or review.git("stash", "create").stdout.strip() or "HEAD"
    head_revision = review.git("rev-parse", "--verify", f"{head_reference}^{{commit}}").stdout.strip()
    head_tests = [change.head_path for change in review.changes if change.head_path and prove_tests.is_test_path(change.head_path)]
    untracked_tests = [path for path in head_tests if path in review.untracked]
    head_only_tests = [change.head_path for change in review.changes if change.base_path is None and change.head_path in head_tests]

    add_worktree(review, head_tree, head_revision)
    add_worktree(review, base_tree, review.merge_base)
    copy_untracked(review, review.untracked, head_tree)
    check_out_into(base_tree, head_revision, [path for path in head_tests if path not in untracked_tests])
    copy_untracked(review, untracked_tests, base_tree)

    if not clone_ignored_entries(review, [head_tree, base_tree]):
        return None

    return Checkouts(head_tree, base_tree, head_only_tests)


@contextlib.contextmanager
def checkouts_for(review: ReviewRange) -> Iterator[Checkouts | str]:
    root = scratch_root(review)

    try:
        root.mkdir(exist_ok=True)
        scratch = pathlib.Path(tempfile.mkdtemp(prefix=f"{os.getpid()}-", dir=root))
    except OSError:
        yield UNWRITABLE
        return

    head_tree, base_tree = scratch / "head", scratch / "base"

    try:
        yield prepare_trees(review, head_tree, base_tree) or UNCLONABLE
    finally:
        for tree in (head_tree, base_tree):
            if tree.exists():
                review.git("worktree", "remove", "--force", str(tree))

        review.git("worktree", "prune")
        shutil.rmtree(scratch, ignore_errors=True)
        remove_if_empty(root)


def reproduce(findings: list[dict], review: ReviewRange) -> None:
    runnable = [finding for finding in findings if finding.get("reproduction")]

    for finding in runnable:
        if not is_test_command(finding["reproduction"]):
            finding["reproduction_result"] = "unverified: not a test command"

    safe = [finding for finding in runnable if "reproduction_result" not in finding]

    if not safe:
        return

    with checkouts_for(review) as checkouts:
        for finding in safe:
            is_ready = isinstance(checkouts, Checkouts)
            finding["reproduction_result"] = reproduction_result(finding["reproduction"], checkouts) if is_ready else checkouts


def apply_reproduction(finding: dict) -> None:
    result = finding.get("reproduction_result")

    if result == "passes on base":
        finding["attribution"] = "introduced"
    elif result == "fails on base too" and finding["evidence"].get("base_count", 0) > 0:
        finding["attribution"] = "pre-existing"


def attribute_one(finding: object, review: ReviewRange) -> dict:
    if not isinstance(finding, dict):
        return {"finding": finding, "attribution": "unattributed", "error": "not an object"}

    try:
        finding["attribution"], finding["evidence"] = classify(finding, review)
    except (TypeError, ValueError) as error:
        return {**finding, "attribution": "unattributed", "error": str(error)}

    apply_reproduction(finding)

    return finding


def snippet_near_line(finding: dict, review: ReviewRange) -> bool:
    snippet, line = finding.get("snippet"), cited_line(finding)

    if not finding.get("file") or not isinstance(snippet, str) or not snippet.strip() or line is None:
        return False

    path = relative_path(finding["file"], review.root)
    change = review.change_at(path)
    head_text = review.text("head", change.head_path if change else path)
    spans = occurrences(head_text, snippet)

    if len(normalise(snippet)) < MEANINGFUL_SNIPPET_CHARACTERS:
        spans = [span for span in spans if is_whole_lines(head_text, span, snippet)]

    return any(span.start - NEAR_LINES <= line < span.stop + NEAR_LINES for span in spans)


def is_whole_lines(text: str, span: range, snippet: str) -> bool:
    lines = text.splitlines()
    wanted = [normalise(line) for line in snippet.splitlines() if normalise(line)]

    return [normalise(lines[number - 1]) for number in span] == wanted


def has_code_evidence(finding: dict, review: ReviewRange) -> bool:
    if finding.get("reproduction_result") in REPRODUCED_ON_HEAD:
        return True

    evidence = finding.get("evidence")

    if isinstance(evidence, dict) and evidence.get("removed_by_change"):
        return True

    try:
        return snippet_near_line(finding, review)
    except (TypeError, ValueError):
        return False


def resolved_path(text: str, root: pathlib.Path) -> pathlib.Path:
    path = pathlib.Path(os.path.expandvars(text)).expanduser()

    return (path if path.is_absolute() else root / path).resolve()


def rule_location(source: object, root: pathlib.Path) -> tuple[pathlib.Path, int] | None:
    match = RULE_SOURCE.match(source.strip()) if isinstance(source, str) else None

    if match is None:
        return None

    path = resolved_path(match["path"], root)
    line = int(match["line"])

    return (path, line) if path.is_file() and 1 <= line <= len(read_file(path).splitlines()) else None


def cites_rule_source(finding: dict, review: ReviewRange) -> bool:
    source = finding.get("rule_source")

    return source == GOAL_SOURCE or rule_location(source, review.root) is not None


def set_aside_entries(root: pathlib.Path) -> list[tuple[pathlib.Path, int | None]]:
    config_home = pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config")
    entries = []

    for row in read_file(config_home / "agents" / "review-code").splitlines():
        keyword, _, source = row.strip().partition(" ")

        if keyword != SET_ASIDE_KEYWORD or not source.strip():
            continue

        match = RULE_SOURCE.match(source.strip())
        entries.append((resolved_path(match["path"], root), int(match["line"])) if match else (resolved_path(source.strip(), root), None))

    return entries


def is_set_aside(finding: dict, entries: list[tuple[pathlib.Path, int | None]], root: pathlib.Path) -> bool:
    location = rule_location(finding.get("rule_source"), root)

    return location is not None and any(path == location[0] and line in (None, location[1]) for path, line in entries)


def someone_elses(pull_request: object) -> bool:
    author = pull_request.get("author") if isinstance(pull_request, dict) else None

    if not author:
        return False

    try:
        return diff_context.gh_json("api", "user").get("login") != author
    except (diff_context.LookupFailed, AttributeError):
        return False


def set_aside_personal_rules(report: dict[str, object], context: dict[str, object], root: pathlib.Path) -> None:
    entries = set_aside_entries(root)
    applies = bool(entries) and someone_elses(context.get("pull_request"))
    report["set_aside"] = [finding for finding in report["findings"] if applies and is_set_aside(finding, entries, root)]
    report["findings"] = [finding for finding in report["findings"] if finding not in report["set_aside"]]


def downgrade_reason(finding: dict, review: ReviewRange) -> str | None:
    if not has_code_evidence(finding, review):
        return NO_CODE_EVIDENCE

    if not cites_rule_source(finding, review):
        return RULE_SOURCE_NOT_CITED

    return None


def require_evidence(finding: dict, review: ReviewRange) -> None:
    if finding.get("confidence") != "confirmed":
        return

    reason = downgrade_reason(finding, review)

    if reason is None:
        return

    finding["confidence"] = "plausible"
    finding["downgraded"] = reason


def attribute(findings: list[object], review: ReviewRange) -> list[dict]:
    reproduce([finding for finding in findings if isinstance(finding, dict)], review)
    attributed = [attribute_one(finding, review) for finding in findings]

    for finding in attributed:
        require_evidence(finding, review)

    return attributed


def has_verdict(verdict: object) -> bool:
    if not isinstance(verdict, dict) or verdict.get("verdict") not in THREAD_VERDICTS:
        return False

    reason = verdict.get("reason")

    return isinstance(reason, str) and reason.strip() != ""


def unjudged(thread: dict) -> dict:
    details = dict(thread)
    identifier = details.pop("id")

    return {"thread": identifier, **details, "attribution": "unverified", "error": "no verdict with a reason"}


def judge_threads(threads: list[dict], verdicts: list[object]) -> tuple[list[dict], list[dict]]:
    verdicts_by_thread = {verdict.get("id"): verdict for verdict in verdicts if has_verdict(verdict)}
    judged, unjudged_threads = [], []

    for thread in threads:
        verdict = verdicts_by_thread.get(thread["id"])

        if verdict is None:
            unjudged_threads.append(unjudged(thread))
            continue

        judged.append({**thread, "verdict": verdict["verdict"], "reason": verdict["reason"]})

    return judged, unjudged_threads


def has_name_verdict(verdict: object) -> bool:
    if not isinstance(verdict, dict) or verdict.get("verdict") not in NAME_VERDICTS:
        return False

    reason = verdict.get("reason")

    return isinstance(reason, str) and reason.strip() != ""


def unjudged_names(root: pathlib.Path, merge_base: str, head_reference: str, verdicts: list[object]) -> list[dict]:
    judged = {verdict["name"] for verdict in verdicts if has_name_verdict(verdict)}
    names = diff_context.added_names(root, f"{merge_base}...{head_reference}")

    return [{"name": name, "error": "no naming verdict with a reason"} for name in names if name not in judged]


def read_findings(source: str) -> tuple[list[object], list[object], list[object]]:
    try:
        data = json.loads(source)
    except json.JSONDecodeError as error:
        raise SystemExit(f"attribute-findings: findings are not JSON: {error}")

    findings = data.get("findings", []) if isinstance(data, dict) else data
    verdicts = data.get("threads", []) if isinstance(data, dict) else []
    name_verdicts = data.get("names", []) if isinstance(data, dict) else []

    if not isinstance(findings, list):
        raise SystemExit("attribute-findings: expected a list of findings")

    return findings, verdicts if isinstance(verdicts, list) else [], name_verdicts if isinstance(name_verdicts, list) else []


def could_not_run(root: pathlib.Path, context: dict[str, object]) -> list[str]:
    lookup_failure = [f"pull request lookup: {context['error']}"] if "error" in context else []

    return diff_context.missing_dependencies(root) + lookup_failure


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sort review findings into introduced, pre-existing and improved by the diff range.")
    parser.add_argument("base", nargs="?", help="Branch base ref (defaults to the detected trunk)")
    parser.add_argument("--head", help="Head ref (defaults to the working tree, uncommitted and untracked files included)")
    parser.add_argument("--findings", type=argparse.FileType(), default=sys.stdin, help="Findings JSON file (defaults to stdin)")
    parser.add_argument("--pr", help="Pull request number or URL (defaults to the open pull request for the head branch)")
    arguments = parser.parse_args(argv)

    root = pathlib.Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    base = arguments.base or diff_context.detect_base(root)
    head_reference = arguments.head or "HEAD"
    merge_base = diff_context.git(root, "merge-base", base, head_reference).stdout.strip()

    if not merge_base:
        raise SystemExit(f"attribute-findings: no merge base between {base} and {head_reference}")

    findings, verdicts, name_verdicts = read_findings(arguments.findings.read())
    head_sha = diff_context.git(root, "rev-parse", "--verify", f"{head_reference}^{{commit}}").stdout.strip()
    checkout_sha = diff_context.git(root, "rev-parse", "HEAD").stdout.strip()
    checkout_branch = diff_context.git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    head_branch = checkout_branch if head_sha == checkout_sha else arguments.head
    context = diff_context.pull_request_context(head_branch, head_sha, arguments.pr)
    review = ReviewRange(root, merge_base, arguments.head)
    clear_stale_scratch(review)
    collect_changes(review)
    attributed = attribute(findings, review)
    judged_threads, unjudged_threads = judge_threads(context.get("threads", []), verdicts)

    report: dict[str, object] = {"could_not_run": could_not_run(root, context), "base": base, "merge_base": merge_base, "head": arguments.head or "working tree"}
    report.update({group: [finding for finding in attributed if GROUPS[finding["attribution"]] == group] for group in GROUPS.values()})
    report["unverified"] += unjudged_threads
    report["unjudged_names"] = unjudged_names(root, merge_base, head_reference, name_verdicts)
    report["threads"] = judged_threads
    set_aside_personal_rules(report, context, root)
    print(json.dumps(report, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
