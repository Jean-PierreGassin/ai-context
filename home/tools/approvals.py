from __future__ import annotations

import itertools
import pathlib
import re

import merges
from changes import try_git
from github import action_of, value_of
from shell import Command, resolve


def git_parts(command: Command) -> tuple[str, str, list[str]]:
    words, directory = command.words[1:], command.directory

    while words and words[0].startswith("-"):
        if words[0] == "-C" and len(words) > 1:
            directory = resolve(directory, words[1])

        words = words[2:] if words[0] in ("-C", "-c") else words[1:]

    return (directory, words[0], words[1:]) if words else (directory, "", [])


def turns_hooks_off_for_good(directory: str, arguments: list[str]) -> bool:
    change = re.search(r"(--unset\S* |unset )?core\.hooksPath ?(\S*)", " ".join(arguments), re.IGNORECASE)

    if not change or not (change[1] or change[2]):
        return False

    hooks = pathlib.Path(resolve(directory, change[2]))

    return bool(change[1]) or not hooks.is_dir() or not any(hooks.iterdir())


def skips_hooks(command: Command) -> bool:
    if command.name != "git":
        return False

    directory, subcommand, arguments = git_parts(command)
    hooked = {"commit", "push", "pull", "merge", "am", "rebase", "cherry-pick", "revert"}
    takes_value = {"-m", "--message", "-F", "--file", "-C", "-c", "--author", "--date", "--trailer", "-t", "--template"}
    flags = [word for before, word in itertools.pairwise(["", *arguments]) if before not in takes_value]
    has_short_flag = subcommand == "commit" and any(re.match(r"-[aeqsvzp]*n", flag) for flag in flags)
    turns_hooks_off = re.search(r"core\.hooksPath=(/dev/null)?(\s|$)", " ".join(command.words), re.IGNORECASE)
    skips_manager = any(name in command.environment for name in ("HUSKY", "LEFTHOOK", "SKIP"))

    if subcommand == "config":
        return turns_hooks_off_for_good(directory, arguments)

    return subcommand in hooked and bool("--no-verify" in flags or has_short_flag or turns_hooks_off or skips_manager)


def pushed_to_shared_branch(command: Command) -> str:
    directory, _, arguments = git_parts(command)
    names = [word for word in arguments if not word.startswith("-")][1:]
    branch = try_git(directory, "branch", "--show-current")
    destinations = {name.lstrip("+").rpartition(":")[2].removeprefix("refs/heads/") for name in names} or {branch}
    tags = try_git(directory, "tag", "--list").split()
    trunk = try_git(directory, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")

    if any(re.match(r"--force|-[a-z]*f|--mirror|--all|--branches", word) or word.startswith("+") for word in arguments):
        return "This can rewrite published history or push the main branch."

    if any(
        word in ("--tags", "--follow-tags", "tag") or word in tags or re.match(r"(refs/tags/|v?\d+\.\d+)", word)
        for word in arguments
    ):
        return "Pushing a tag can release."

    is_trunk = {branch if name == "HEAD" else name for name in destinations} & {"main", "master", trunk or "main"}

    return "This pushes straight to the main branch." if is_trunk else ""


def posts_through_api(words: list[str]) -> bool:
    is_write = bool(value_of(words, "-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"))
    is_read = value_of(words, "-X", "--method").upper() == "GET"
    shared = r"/(comments|reviews|requested_reviewers|merge|merges|releases|dispatches)\b|mutation.*(merge|addComment|Review\b)"

    return is_write and not is_read and bool(re.search(shared, " ".join(words), re.DOTALL | re.IGNORECASE))


def needs_yes(command: Command) -> str:
    words = command.words

    if command.name == "git" and git_parts(command)[1] == "push" and "--dry-run" not in words:
        return pushed_to_shared_branch(command)

    if "publish" in words and command.name in ("npm", "pnpm", "yarn", "cargo", "uv") and "--dry-run" not in words:
        return "This publishes a release."

    if command.name.startswith("python") and "--after-person" in words:
        return "Only the user can reopen the final check after three failed rounds."

    if command.name != "gh":
        return ""

    action = action_of(command)
    opens_ready = action == "pr create" and not {"--draft", "-d"} & set(words)

    if (action == "pr ready" or opens_ready) and "--undo" not in words and not merges.is_allowed(command):
        return "Marking Ready is the user's call in a repository outside merge-allowed. Open it as a Draft."

    if action in {"release create", "release edit", "release delete", "workflow run"}:
        return "This can release."

    is_bot_trigger = re.fullmatch(r"@\S+ (full )?review", value_of(words, "-b", "--body"))
    closing_note = action in {"pr close", "pr reopen", "issue close", "issue reopen"} and value_of(
        words, "-c", "--comment"
    )
    is_comment = closing_note or (action in {"pr comment", "issue comment"} and not is_bot_trigger)

    if is_comment or action == "pr review" or "--add-reviewer" in words or posts_through_api(words):
        return "This posts as the user, who approves the exact text first."

    return ""
