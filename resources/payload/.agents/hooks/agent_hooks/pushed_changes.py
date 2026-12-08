from __future__ import annotations

import subprocess
from dataclasses import dataclass

from agent_hooks import repository, shell
from agent_hooks.added_lines import HUNK_HEADER
from agent_hooks.denylist import Text, UnreadableError
from agent_hooks.watch_pr import PUSH_OPTIONS_WITH_VALUES

PUBLISHES_NOTHING = {"--delete", "-d", "--dry-run", "-n"}
EVERY_BRANCH = {"--all", "--branches", "--mirror"}
DIFF_HEADER = "diff --git "
FILE_NAME = " (file name)"
SHORT_COMMIT_LENGTH = 12


@dataclass(frozen=True)
class Push:
    directory: str
    remote: str
    url: str
    revisions: list[str]
    branches: list[str]


def default_remote(directory: str, branch: str) -> str:
    keys = ("branch." + branch + ".pushRemote", "remote.pushDefault", "branch." + branch + ".remote")
    configured = (repository.git(directory, "config", "--get", key) for key in keys)

    return next((remote for remote in configured if remote), "origin")


def destination(source: str, target: str, current_branch: str) -> str:
    name = target or (current_branch if source == "HEAD" else source)

    return name.removeprefix("refs/heads/")


def push(directory: str, push_arguments: list[str]) -> Push | None:
    arguments = shell.parse_arguments(push_arguments, PUSH_OPTIONS_WITH_VALUES)

    if arguments.flags & PUBLISHES_NOTHING:
        return None

    current_branch = repository.git(directory, "symbolic-ref", "--quiet", "--short", "HEAD")
    remote, *refspecs = arguments.operands or [default_remote(directory, current_branch)]
    revisions = ["--branches"] if arguments.flags & EVERY_BRANCH else []
    revisions += ["--tags"] if "--tags" in arguments.flags else []
    branches = []

    for refspec in refspecs or ([] if revisions else ["HEAD"]):
        source, _, target = refspec.removeprefix("+").partition(":")

        if source:
            revisions.append(source)
            branches.append(destination(source, target, current_branch))

    url = repository.git(directory, "remote", "get-url", "--push", remote)

    return Push(directory, remote, url, revisions, branches)


def diff_path(header: str) -> str:
    paths = header.removeprefix(DIFF_HEADER)
    is_quoted = paths.startswith('"')
    start = len('"a/') if is_quoted else len("a/")
    separator_length = len('" "') if is_quoted else len(" ")
    path_length = (len(paths) - 2 * start - separator_length) // 2

    return paths[start : start + path_length]


def patch_texts(patch: str) -> list[Text]:
    texts: list[Text] = []
    path = ""
    number = 0
    in_hunk = False

    for line in patch.splitlines():
        hunk = HUNK_HEADER.match(line)

        if line.startswith(DIFF_HEADER):
            path, in_hunk = diff_path(line), False
        elif hunk:
            number, in_hunk = int(hunk.group(1)), True
        elif in_hunk and line.startswith("+"):
            texts.append((path + ":" + str(number), line[1:]))
            number += 1
        elif not in_hunk and line.startswith("rename to "):
            path = line.removeprefix("rename to ").strip('"')
            texts.append((path + FILE_NAME, path))
        elif not in_hunk and line.startswith("new file mode"):
            texts.append((path + FILE_NAME, path))

    return texts


def checked_git(directory: str, *arguments: str) -> str:
    completed = subprocess.run(["git", "-C", directory, *arguments], capture_output=True, text=True, errors="replace", check=False)

    if completed.returncode != 0:
        raise UnreadableError("The public repository check could not read the commits this push publishes. Check the remote and branch, then retry.")

    return completed.stdout


def texts(pushed: Push) -> list[Text]:
    exclusions = ["--remotes=" + pushed.remote] if pushed.url else ["--remotes"]
    log = checked_git(
        pushed.directory,
        "-c",
        "core.quotePath=false",
        "log",
        "--patch",
        "--unified=0",
        "--find-renames",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--format=%x00%H%n%B%x00",
        *pushed.revisions,
        "--not",
        *exclusions,
        "--",
    )
    parts = log.split("\0")
    found: list[Text] = [(branch + " (branch name)", branch) for branch in pushed.branches]

    for header, patch in zip(parts[1::2], parts[2::2]):
        commit, _, message = header.partition("\n")
        found.append(("commit " + commit[:SHORT_COMMIT_LENGTH] + " message", message))
        found.extend(patch_texts(patch))

    return found
