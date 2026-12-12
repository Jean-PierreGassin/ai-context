import itertools
import pathlib
import re

from approvals import git_parts
from shell import Command, resolve


def has_hooks(directory: str, folder: str) -> bool:
    hooks = pathlib.Path(resolve(directory, folder))

    return bool(folder) and hooks.is_dir() and any(hooks.iterdir())


def turns_hooks_off_for_good(directory: str, arguments: list[str]) -> bool:
    words = [word.lower() for word in arguments]

    if "core.hookspath" not in words:
        return False

    folder = "".join(arguments[words.index("core.hookspath") + 1 :][:1])
    is_removal = any(word.lstrip("-").startswith("unset") for word in words)

    return is_removal or bool(folder) and not has_hooks(directory, folder)


def skips_hooks(command: Command) -> bool:
    if command.name != "git":
        return False

    directory, subcommand, arguments = git_parts(command)
    takes_value = {"-m", "--message", "-F", "--file", "-C", "-c", "--author", "--date", "--trailer", "-t", "--template"}
    flags = [word for before, word in itertools.pairwise(["", *arguments]) if before not in takes_value]
    has_short_flag = subcommand == "commit" and any(re.match(r"-[aeqsvzp]*n", flag) for flag in flags)
    folders = [word.partition("=")[2] for word in command.words if word.lower().startswith("core.hookspath=")]
    turns_hooks_off = any(not has_hooks(directory, folder) for folder in folders)
    skips_manager = any(name in command.environment for name in ("HUSKY", "LEFTHOOK", "SKIP"))

    if subcommand == "config":
        return turns_hooks_off_for_good(directory, arguments)

    if subcommand not in {"commit", "push", "pull", "merge", "am", "rebase", "cherry-pick", "revert"}:
        return False

    return "--no-verify" in flags or has_short_flag or turns_hooks_off or skips_manager
