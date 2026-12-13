import itertools
import pathlib
import re
import tempfile

from changes import agents
from shell import UNKNOWN, Command, resolve

HOME = pathlib.Path.home().resolve()
SCRATCH_ROOTS = {pathlib.Path(path).resolve() for path in ("/tmp", "/var/tmp", tempfile.gettempdir())}


def targets(command: Command) -> list[str]:
    arguments = command.words[1:]
    flags = [word for word in arguments if word.startswith("-")]

    if command.name == "rm" and any(re.fullmatch(r"--recursive|-[a-zA-Z]*[rR][a-zA-Z]*", flag) for flag in flags):
        return [word for word in arguments if not word.startswith("-")]

    if command.name == "find" and ("-delete" in flags or re.search(r"-exec(dir)? rm ", " ".join(arguments))):
        is_narrowed = any(re.fullmatch(r"-(i?name|i?path|i?regex|empty)", flag) for flag in flags)
        after_options = [*itertools.dropwhile(lambda word: word in ("-L", "-H", "-P", "-E", "-x"), arguments)]
        folders = [*itertools.takewhile(lambda word: word[:1] not in "-(!", after_options)]

        return [] if is_narrowed else folders or ["."]

    return []


def why_protected(path: pathlib.Path) -> str:
    installed = {target.split("/")[0] for agent in agents().values() for target in agent["files"]}
    shared = {"", ".config", ".local/share", ".local/state", *installed}

    if path in SCRATCH_ROOTS or re.search(r"/claude-\d+(/s)?$", str(path)):
        return "every session's scratch files"

    if path == HOME or path in HOME.parents or path.parent == pathlib.Path("/"):
        return "the home folder or a system folder"

    if any(root in path.parents for root in SCRATCH_ROOTS) and HOME not in path.parents:
        return ""

    if path.parent in [HOME / name for name in shared]:
        return "a folder shared by other work"

    if path.name == ".git" or (path / ".git").exists():
        return "a repository or worktree root"

    return "a folder of repositories" if any(path.glob("*/.git")) else ""


def problem(command: Command) -> str:
    for target in targets(command):
        folder = re.sub(r"(^|/)(\.?\*+)$", r"\1", target) or "."
        resolved = pathlib.Path(resolve(command.directory, folder))

        if not target or UNKNOWN in target:
            continue

        if reason := why_protected(resolved.parent.resolve() / resolved.name):
            return f"{target} is {reason} ({resolved}). Delete only paths you created; ask the user to remove this."

    return ""
