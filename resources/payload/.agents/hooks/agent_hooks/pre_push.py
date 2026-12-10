from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from agent_hooks import denylist, pushed_changes, repository, repository_visibility
from agent_hooks.denylist import Block

ZERO = "0"
UPDATE_FIELDS = 4
TAG_FIELDS = 3


@dataclass(frozen=True)
class Update:
    local_ref: str
    local_sha: str
    remote_ref: str
    remote_sha: str


def updates(lines: str) -> list[Update]:
    fields = [line.split() for line in lines.splitlines()]

    return [Update(*parts) for parts in fields if len(parts) == UPDATE_FIELDS and parts[1].strip(ZERO)]


def existing(directory: str, shas: list[str]) -> list[str]:
    if not shas:
        return []

    checked = pushed_changes.checked_git(directory, "cat-file", "--batch-check", given="\n".join(shas) + "\n")

    return [line.split()[0] for line in checked.splitlines() if not line.endswith(" missing")]


def remote_shas(directory: str, url: str, is_named: bool) -> list[str]:
    if is_named:
        return []

    advertised = repository.git(directory, "ls-remote", "--", url)

    return [line.split()[0] for line in advertised.splitlines() if line.strip()]


def tag_messages(directory: str, shas: set[str]) -> list[Block]:
    listing = repository.git_output(directory, "for-each-ref", "--format=%(objectname)%00%(objecttype)%00%(contents)%00", "refs/")
    fields = listing.split("\0")
    triples = zip(fields[0::TAG_FIELDS], fields[1::TAG_FIELDS], fields[2::TAG_FIELDS])
    messages = {sha.strip(): message for sha, kind, message in triples if kind == "tag" and sha.strip() in shas}

    return [Block("tag " + sha[: pushed_changes.SHORT_COMMIT_LENGTH] + " message", message) for sha, message in messages.items()]


def pushed_blocks(directory: str, remote: str, url: str, pushed: list[Update]) -> list[Block]:
    is_named = bool(repository.git(directory, "config", "--get", "remote." + remote + ".url"))
    known = [update.remote_sha for update in pushed if update.remote_sha.strip(ZERO)] + remote_shas(directory, url, is_named)
    exclusions = (["--remotes=" + remote] if is_named else []) + existing(directory, known)
    local_shas = [update.local_sha for update in pushed]
    refs = [pushed_changes.short_ref(update.remote_ref) for update in pushed]

    return pushed_changes.ref_blocks(refs) + tag_messages(directory, set(local_shas)) + pushed_changes.blocks(directory, local_shas, exclusions)


def repository_name(directory: str, remote: str, url: str) -> str:
    configured = repository.git(directory, "config", "--get", "remote." + remote + ".url")

    return repository_visibility.from_url(configured or url)


def refusal(directory: str, remote: str, url: str, pushed: list[Update]) -> str:
    if not denylist.list_path().exists():
        print("No " + denylist.LIST_NAME + " at " + str(denylist.list_path()) + ", so this push is not checked for private terms.", file=sys.stderr)
        return ""

    name = repository_name(directory, remote, url)

    if repository_visibility.is_private(name):
        return ""

    try:
        hits = denylist.scan(denylist.load(), pushed_blocks(directory, remote, url, pushed))
    except (denylist.InvalidPatternError, denylist.UnreadableError) as error:
        return str(error)

    visibility = repository_visibility.visibility(name).lower() or "of unknown visibility"

    return denylist.report((name or url) + " (" + visibility + ")", hits) if hits else ""


def main(arguments: list[str]) -> int:
    remote, url = (arguments + ["", ""])[:2]
    pushed = updates(sys.stdin.read())

    if not pushed:
        return 0

    try:
        reason = refusal(os.getcwd(), remote, url or remote, pushed)
    except Exception as error:
        reason = "The public repository check failed (" + type(error).__name__ + "), so this push is blocked until it works again."

    if reason:
        print(reason, file=sys.stderr)

    return 1 if reason else 0
