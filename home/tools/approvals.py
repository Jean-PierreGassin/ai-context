from __future__ import annotations

import itertools
import json
import re
import subprocess

import records
from changes import repository, setting, try_git
from shell import Command, resolve


def git_parts(command: Command) -> tuple[str, str, list[str]]:
    words, directory = command.words[1:], command.directory

    while words and words[0].startswith("-"):
        if words[0] == "-C" and len(words) > 1:
            directory = resolve(directory, words[1])

        words = words[2:] if words[0] in ("-C", "-c") else words[1:]

    return (directory, words[0], words[1:]) if words else (directory, "", [])


def skips_hooks(command: Command) -> bool:
    if command.name != "git":
        return False

    _, subcommand, arguments = git_parts(command)
    hooked = {"commit", "push", "pull", "merge", "am", "rebase", "cherry-pick", "revert"}
    takes_value = {"-m", "--message", "-F", "--file", "-C", "-c", "--author", "--date", "--trailer", "-t", "--template"}
    flags = [word for before, word in itertools.pairwise(["", *arguments]) if before not in takes_value]
    has_short_flag = subcommand == "commit" and any(re.match(r"-[aeqsvzp]*n", flag) for flag in flags)
    turns_hooks_off = re.search(r"core\.hooksPath=(/dev/null)?(\s|$)", " ".join(command.words), re.IGNORECASE)
    skips_manager = any(name in command.environment for name in ("HUSKY", "LEFTHOOK", "SKIP"))

    if subcommand == "config":
        return bool(re.search(r"core\.hooksPath \S+", " ".join(arguments), re.IGNORECASE)) and "--get" not in arguments

    return subcommand in hooked and bool("--no-verify" in flags or has_short_flag or turns_hooks_off or skips_manager)


def value_of(words: list[str], *options: str) -> str:
    pairs = [(word, after) for word, after in itertools.pairwise(words) if word in options]
    joined = [word.partition("=")[::2] for word in words if word.partition("=")[0] in options and "=" in word]

    return next((value for _, value in [*pairs, *joined]), "")


def target_repository(command: Command) -> str:
    linked = re.search(r"github\.com/([\w.-]+/[\w.-]+)/pull/", " ".join(command.words))

    return (value_of(command.words, "-R", "--repo") or (linked[1] if linked else repository(command.directory))).lower()


def is_merge_allowed(command: Command) -> bool:
    return target_repository(command) in {line.lower() for line in setting("merge-allowed")}


def unproven_merge(command: Command) -> str:
    if f"{command.name} {command.action}" != "gh pr merge" or not is_merge_allowed(command):
        return ""

    number = [word for word in command.words if re.search(r"^\d+$|/pull/\d+", word)]
    view = ["gh", "pr", "view", *number, "-R", target_repository(command), "--json", "headRefOid,statusCheckRollup"]
    view = view if number else ["gh", "pr", "view", "--json", "headRefOid,statusCheckRollup"]
    found = subprocess.run(view, cwd=command.directory, capture_output=True, text=True, check=False)

    if found.returncode != 0:
        return "The pull request could not be read, so its checks are unknown: " + found.stderr.strip()

    pull_request = json.loads(found.stdout)
    states = {check.get("conclusion") or check.get("state") for check in pull_request["statusCheckRollup"]}

    if states - {"SUCCESS", "NEUTRAL", "SKIPPED"}:
        return "Its checks are not green yet."

    if not records.has_passed(pull_request["headRefOid"]):
        return "Its head commit has no passing final check. Run final_check.py on that commit first."

    return ""


def pushed_to_shared_branch(command: Command) -> str:
    directory, _, arguments = git_parts(command)
    names = [word for word in arguments if not word.startswith("-")][1:]
    branch = try_git(directory, "branch", "--show-current")
    destinations = {name.lstrip("+").rpartition(":")[2].removeprefix("refs/heads/") for name in names} or {branch}
    trunk = try_git(directory, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")

    if any(re.match(r"--force|-[a-z]*f|--mirror", word) or word.startswith("+") for word in arguments):
        return "Force-pushing rewrites published history."

    if any(
        word in ("--tags", "--follow-tags", "tag") or re.match(r"(refs/tags/)?v?\d+\.\d+", word) for word in arguments
    ):
        return "Pushing a tag can release."

    is_trunk = {branch if name == "HEAD" else name for name in destinations} & {"main", "master", trunk or "main"}

    return "This pushes straight to the main branch." if is_trunk else ""


def posts_through_api(words: list[str]) -> bool:
    is_write = (
        bool(value_of(words, "-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")) or "-XPOST" in words
    )
    is_read = value_of(words, "-X", "--method").upper() == "GET"
    shared = r"/(comments|reviews|requested_reviewers|merge|merges|releases|dispatches)\b|mutation.*(merge|addComment|Review\b)"

    return is_write and not is_read and bool(re.search(shared, " ".join(words), re.DOTALL | re.IGNORECASE))


def needs_yes(command: Command) -> str:
    words = command.words

    if command.name == "git" and git_parts(command)[1] == "push" and "--dry-run" not in words:
        return pushed_to_shared_branch(command)

    if (
        "publish" in command.action.split()
        and command.name in ("npm", "pnpm", "yarn", "cargo", "uv")
        and "--dry-run" not in words
    ):
        return "This publishes a release."

    if command.name.startswith("python") and "--after-person" in words:
        return "Only the user can reopen the final check after three failed rounds."

    if command.name != "gh":
        return ""

    if command.action in {"pr merge", "pr ready"} and not is_merge_allowed(command):
        return "Merging or marking Ready is the user's call in a repository outside merge-allowed."

    if command.action in {"release create", "release edit", "release delete", "workflow run"}:
        return "This can release."

    is_bot_trigger = re.fullmatch(r"@\S+ (full )?review", value_of(words, "-b", "--body"))
    is_comment = command.action in {"pr comment", "issue comment"} and not is_bot_trigger

    if is_comment or command.action == "pr review" or "--add-reviewer" in words or posts_through_api(words):
        return "This posts as the user, who approves the exact text first."

    return ""
