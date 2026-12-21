import itertools
import os
import pathlib
import re

import shell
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

    return is_removal or (bool(folder) and not has_hooks(directory, folder))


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

    return subcommand in {"commit", "push", "pull", "merge", "am", "rebase", "cherry-pick", "revert"} and (
        "--no-verify" in flags or has_short_flag or turns_hooks_off or skips_manager
    )


def script_skips_hooks(command: Command) -> bool:
    runners = {"sh", "bash", "zsh", "python", "python3", "node", "php", "ruby", "perl"}
    named = [word for word in command.words[1:] if not word.startswith("-")][:1] if command.name in runners else []
    named += [command.words[0]] if command.words and "/" in command.words[0] else []
    paths = [pathlib.Path(resolve(command.directory, word)) for word in named]
    biggest_script = 200_000
    scripts = [path for path in paths if os.path.isfile(path) and path.stat().st_size < biggest_script]  # noqa: PTH113, RUF100

    for path in scripts:
        text = path.read_text(errors="replace")
        is_shell = path.suffix in {".sh", ".bash", ".zsh"} or (text.startswith("#!") and "sh" in text.split("\n")[0])
        found = shell.commands(text, command.directory) if is_shell else []

        if any(skips_hooks(each) for each in found) or re.search(r"\bgit\b.*(?:--no-verify|HUSKY=0)", text):
            return True

    return False
