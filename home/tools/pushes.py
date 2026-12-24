import re

from approvals import git_parts, push_targets
from changes import try_git
from shell import UNKNOWN, Command


def short_flags(arguments: list[str]) -> str:
    return "".join(word[1:].partition("o")[0] for word in arguments if re.match(r"-\w", word))


def is_forced(arguments: list[str], names: list[str]) -> bool:
    long = any(re.fullmatch(r"--force(-with-lease(=.*)?)?|--mirror", word) for word in arguments)

    return long or "f" in short_flags(arguments) or any(name.startswith("+") for name in names)


def landing_branch(directory: str, remote: str, branch: str) -> str:
    current = branch or try_git(directory, "branch", "--show-current")
    tracked = try_git(directory, "rev-parse", "--abbrev-ref", f"{current}@{{push}}")

    return tracked.removeprefix(f"{remote}/") or current


def destinations(directory: str, arguments: list[str], branch: str) -> list[str]:
    remote, names = push_targets(arguments)

    if not names:
        return [] if "--tags" in arguments else [landing_branch(directory, remote, branch)]

    current = branch or try_git(directory, "branch", "--show-current")
    targets = [name.lstrip("+").rpartition(":")[2].removeprefix("refs/heads/") for name in names]

    return [current if target in ("", "@", "HEAD", UNKNOWN) else target for target in targets]


def trunks(directory: str, remote: str) -> set[str]:
    default = try_git(directory, "rev-parse", "--abbrev-ref", f"{remote}/HEAD").removeprefix(f"{remote}/")

    return {"main", "master", "*", default} - {""}


def question(command: Command, branch: str) -> str:
    directory, subcommand, arguments = git_parts(command) if command.name == "git" else ("", "", [])

    if subcommand != "push" or "--dry-run" in arguments or "n" in short_flags(arguments):
        return ""

    remote, names = push_targets(arguments)

    if is_forced(arguments, names):
        return "This is a force push, which can overwrite commits on the remote."

    reaches_all = {"--all", "--branches"} & set(arguments)
    is_trunk = reaches_all or trunks(directory, remote) & set(destinations(directory, arguments, branch))

    return "This pushes to trunk. Changes go there through a pull request." if is_trunk else ""
