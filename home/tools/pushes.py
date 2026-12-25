import re

from approvals import git_parts, push_targets
from changes import repository, setting, try_git
from github import action_of
from shell import CHECKED_OUT, UNKNOWN, Command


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

    return [current if target in ("@", "HEAD", CHECKED_OUT) else target for target in targets]


def trunks(directory: str) -> set[str]:
    defaults = try_git(directory, "for-each-ref", "--format=%(symref:lstrip=3)", "refs/remotes/*/HEAD").splitlines()

    return {"main", "master", "*", *filter(None, defaults)}


def is_full_send(directory: str, arguments: list[str], branch: str) -> bool:
    remote, _ = push_targets(arguments)
    current = branch or try_git(directory, "branch", "--show-current")
    default = try_git(directory, "for-each-ref", "--format=%(push:remotename)", f"refs/heads/{current}")
    reached = remote if remote in arguments else default or remote

    return repository(directory, reached) in {line.lower() for line in setting("full-send")}


def question(command: Command, branch: str, command_line: str) -> str:
    directory, subcommand, arguments = git_parts(command) if command.name == "git" else ("", "", [])
    is_dry_run = "--dry-run" in arguments or "n" in short_flags(arguments)
    pushes_stack = action_of(command) in ("stack push", "stack submit", "stack sync")

    if not pushes_stack and (subcommand != "push" or is_dry_run):
        return ""

    if pushes_stack or is_forced(arguments, push_targets(arguments)[1]):
        return "This is a force push, which can overwrite commits on the remote."

    reached = set(destinations(directory, arguments, branch))
    looped = " ".join(re.findall(r"\bfor\s+\w+\s+in\s([^;\n]*)", re.sub(r"\$\([^()]*\)", "", command_line)))

    if UNKNOWN in reached:
        reached |= set(re.findall(r"[\w./-]+", looped))

    is_trunk = {"--all", "--branches"} & set(arguments) or trunks(directory) & reached

    is_asked = is_trunk and not is_full_send(directory, arguments, branch)

    return "This pushes to trunk without a pull request." if is_asked else ""
