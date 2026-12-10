from __future__ import annotations

import secrets
import subprocess
from dataclasses import dataclass

from agent_hooks import repository, shell
from agent_hooks.added_lines import HUNK_HEADER
from agent_hooks.denylist import Block, UnreadableError

PUBLISHES_NOTHING = {"--delete", "-d", "--dry-run", "-n"}
EVERY_BRANCH = {"--all", "--branches", "--mirror"}
DIFF_HEADER = "diff --git "
FILE_NAME = " (file name)"
REF_NAME = " (ref name)"
SHORT_COMMIT_LENGTH = 12
MARKER_BYTES = 16
DEFAULT_COMMIT_LIMIT = 2000
COMMIT_LIMIT_KEY = "publicRepoGuard.maxCommits"
UNREADABLE = "The public repository check could not read the commits this push publishes. Check the remote and branch, then retry."


@dataclass(frozen=True)
class Push:
    directory: str
    remote: str
    url: str
    revisions: list[str]
    refs: list[str]


@dataclass
class Hunk:
    path: str
    first_line: int
    lines: list[str]


def default_remote(directory: str, branch: str) -> str:
    keys = ("branch." + branch + ".pushRemote", "remote.pushDefault", "branch." + branch + ".remote")
    configured = (repository.git(directory, "config", "--get", key) for key in keys)

    return next((remote for remote in configured if remote), "origin")


def destination(source: str, target: str, current_branch: str) -> str:
    name = target or (current_branch if source == "HEAD" else source)

    return short_ref(name)


def short_ref(name: str) -> str:
    return name.removeprefix("refs/heads/").removeprefix("refs/tags/")


def push(directory: str, push_arguments: list[str]) -> Push | None:
    arguments = shell.parse_arguments(push_arguments, shell.PUSH_OPTIONS_WITH_VALUES)

    if arguments.flags & PUBLISHES_NOTHING:
        return None

    current_branch = repository.git(directory, "symbolic-ref", "--quiet", "--short", "HEAD")
    remote, *refspecs = arguments.operands or [default_remote(directory, current_branch)]
    revisions = ["--branches"] if arguments.flags & EVERY_BRANCH else []
    revisions += ["--tags"] if "--tags" in arguments.flags else []
    refs = []

    for refspec in refspecs or ([] if revisions else ["HEAD"]):
        source, target = shell.split_refspec(refspec)

        if source:
            revisions.append(source)
            refs.append(destination(source, target, current_branch))

    url = repository.git(directory, "remote", "get-url", "--push", remote)

    return Push(directory, remote, url, revisions, refs)


def diff_path(header: str) -> str:
    paths = header.removeprefix(DIFF_HEADER)
    is_quoted = paths.startswith('"')
    start = len('"a/') if is_quoted else len("a/")
    separator_length = len('" "') if is_quoted else len(" ")
    path_length = (len(paths) - 2 * start - separator_length) // 2

    return paths[start : start + path_length]


def patch_blocks(patch: str) -> list[Block]:
    names: list[Block] = []
    hunks: list[Hunk] = []
    path = ""
    in_hunk = False

    for line in patch.split("\n"):
        hunk = HUNK_HEADER.match(line)

        if line.startswith(DIFF_HEADER):
            path, in_hunk = diff_path(line), False
        elif hunk:
            hunks.append(Hunk(path, int(hunk.group(1)), []))
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            hunks[-1].lines.append(line[1:])
        elif not in_hunk and line.startswith("rename to "):
            path = line.removeprefix("rename to ").strip('"')
            names.append(Block(path + FILE_NAME, path))
        elif not in_hunk and line.startswith("new file mode"):
            names.append(Block(path + FILE_NAME, path))

    return names + [Block(hunk.path, "\n".join(hunk.lines), hunk.first_line) for hunk in hunks if hunk.lines]


def checked_git(directory: str, *arguments: str, given: str | None = None) -> str:
    try:
        completed = subprocess.run(["git", "-C", directory, *arguments], input=given, capture_output=True, text=True, errors="replace", check=False)
    except OSError:
        raise UnreadableError(UNREADABLE) from None

    if completed.returncode != 0:
        raise UnreadableError(UNREADABLE)

    return completed.stdout


def commit_limit(directory: str) -> int:
    configured = repository.git(directory, "config", "--get", COMMIT_LIMIT_KEY)

    return int(configured) if configured.isdigit() else DEFAULT_COMMIT_LIMIT


def ensure_within_limit(directory: str, revisions: list[str], exclusions: list[str]) -> None:
    count = int(checked_git(directory, "rev-list", "--count", *revisions, "--not", *exclusions, "--").strip() or 0)
    limit = commit_limit(directory)

    if count > limit:
        raise UnreadableError(
            "This push publishes "
            + str(count)
            + " commits, more than "
            + str(limit)
            + " the public repository check reads. Push fewer commits at a time, or raise "
            + COMMIT_LIMIT_KEY
            + " in git config, then retry."
        )


def blocks(directory: str, revisions: list[str], exclusions: list[str]) -> list[Block]:
    if not revisions:
        return []

    ensure_within_limit(directory, revisions, exclusions)
    marker = secrets.token_hex(MARKER_BYTES)
    log = checked_git(
        directory,
        "-c",
        "core.quotePath=false",
        "log",
        "--patch",
        "--text",
        "--diff-merges=remerge",
        "--unified=0",
        "--find-renames",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--format=" + marker + "%n%H%n%B%n" + marker,
        *revisions,
        "--not",
        *exclusions,
        "--",
    )
    parts = log.split(marker)
    found: list[Block] = []

    for header, patch in zip(parts[1::2], parts[2::2]):
        commit, _, message = header.strip("\n").partition("\n")
        found.append(Block("commit " + commit[:SHORT_COMMIT_LENGTH] + " message", message))
        found.extend(patch_blocks(patch))

    return found


def ref_blocks(refs: list[str]) -> list[Block]:
    return [Block(ref + REF_NAME, ref) for ref in refs]


def agent_push_blocks(pushed: Push) -> list[Block]:
    exclusions = ["--remotes=" + pushed.remote] if pushed.url else ["--remotes"]

    return ref_blocks(pushed.refs) + blocks(pushed.directory, pushed.revisions, exclusions)
