import re

from approvals import git_parts, push_targets
from changes import try_git
from github import action_of
from shell import UNKNOWN, Command


def short_flags(arguments: list[str]) -> str:
    return "".join(word[1:].partition("o")[0] for word in arguments if re.match(r"-\w", word))


def is_forced(arguments: list[str], names: list[str]) -> bool:
    long = any(re.fullmatch(r"--force(-with-lease(=.*)?)?|--mirror", word) for word in arguments)

    return long or "f" in short_flags(arguments) or any(name.startswith("+") for name in names)


def destinations(directory: str, arguments: list[str], branch: str) -> list[str]:
    _, names = push_targets(arguments)
    current = branch or try_git(directory, "branch", "--show-current")

    if not names and "--tags" in arguments:
        return []

    if not names:
        return [current, try_git(directory, "for-each-ref", "--format=%(push:lstrip=3)", f"refs/heads/{current}")]

    targets = [re.sub(r"^(refs/)?heads/", "", name.lstrip("+").rpartition(":")[2]) for name in names]

    return [current if target in ("", "@", "HEAD", UNKNOWN) else target for target in targets]


def trunks(directory: str) -> set[str]:
    defaults = try_git(directory, "for-each-ref", "--format=%(symref:lstrip=3)", "refs/remotes/*/HEAD").splitlines()

    return {"main", "master", "*", *filter(None, defaults)}


def question(command: Command, branch: str) -> str:
    directory, subcommand, arguments = git_parts(command) if command.name == "git" else ("", "", [])
    is_dry_run = "--dry-run" in arguments or "n" in short_flags(arguments)
    pushes_stack = action_of(command) in ("stack push", "stack submit", "stack sync")

    if not pushes_stack and (subcommand != "push" or is_dry_run):
        return ""

    if pushes_stack or is_forced(arguments, push_targets(arguments)[1]):
        return "This is a force push, which can overwrite commits on the remote."

    reaches_all = {"--all", "--branches"} & set(arguments)
    is_trunk = reaches_all or trunks(directory) & set(destinations(directory, arguments, branch))

    return "This pushes to trunk without a pull request." if is_trunk else ""
