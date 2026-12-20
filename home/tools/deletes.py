import itertools
import pathlib
import re
import tempfile

from approvals import git_parts
from changes import STATE, agents
from shell import UNKNOWN, Command, resolve

HOME = pathlib.Path.home().resolve()
SCRATCH_ROOTS = {pathlib.Path(path).resolve() for path in ("/tmp", "/var/tmp", tempfile.gettempdir())}
MADE = STATE / "made-repositories"


def place(directory: str, path: str) -> pathlib.Path:
    resolved = pathlib.Path(resolve(directory, path))

    return resolved.parent.resolve() / resolved.name


def made_repository(command: Command) -> str:
    directory, subcommand, arguments = git_parts(command) if command.name == "git" else (command.directory, "", [])

    if command.name == "gh":
        words = [*itertools.takewhile(lambda word: word != "--", command.words[1:])]
        subcommand, arguments = " ".join(words[:2]), words[2:]

    takes_value = re.findall(
        r"\S+",
        "-o --origin -b --branch -u --upload-pack --reference --reference-if-able -c --config --depth --shallow-since"
        " --shallow-exclude --separate-git-dir --template -j --jobs --filter --server-option --bundle-uri --ref-format"
        " --initial-branch --object-format -B --reason --upstream-remote-name",
    )
    pairs = itertools.pairwise(["", *arguments])
    plain = [word for before, word in pairs if word[:1] != "-" and before not in takes_value]
    bare = ".git" if {"--bare", "--mirror"} & set(arguments) else ""

    if subcommand in ("clone", "repo clone") and plain:
        name = plain[1] if len(plain) > 1 else re.split("[/:]", re.sub(r"(\.git)?/*$", "", plain[0]))[-1] + bare
    elif subcommand == "init":
        name = plain[0] if plain else "."
    elif subcommand == "worktree" and plain[:1] == ["add"] and len(plain) > 1:
        name = plain[1]
    else:
        return ""

    if not name or UNKNOWN in name + directory:
        return ""

    path = place(directory, name)
    is_new = not path.exists() or (path.is_dir() and not any(path.iterdir()))

    return str(path) if is_new else ""


def remember(session: str, paths: list[str]) -> None:
    MADE.parent.mkdir(parents=True, exist_ok=True)

    with MADE.open("a") as file:
        file.writelines(f"{session}\t{path}\n" for path in paths)


def made_in(session: str) -> set[pathlib.Path]:
    lines = MADE.read_text().splitlines() if session and MADE.is_file() else []

    return {pathlib.Path(path) for line in lines for owner, _, path in [line.partition("\t")] if owner == session}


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


def why_protected(path: pathlib.Path, made: set[pathlib.Path]) -> str:
    if path in SCRATCH_ROOTS or re.search(r"/claude-\d+(/s)?$", str(path)):
        return "every session's scratch files"

    if path == HOME or path in HOME.parents or path.parent == pathlib.Path("/"):
        return "the home folder or a system folder"

    is_scratch = any(root in path.parents for root in SCRATCH_ROOTS) and HOME not in path.parents

    return "" if is_scratch else why_shared(path, made)


def why_shared(path: pathlib.Path, made: set[pathlib.Path]) -> str:
    installed = {target.split("/")[0] for agent in agents().values() for target in agent["files"]}
    shared = {"", ".config", ".local/share", ".local/state", *installed}

    if path.parent in [HOME / name for name in shared]:
        return "a folder shared by other work"

    is_ours = path in made or any(folder.name == "in" and folder.parent.name == ".amp" for folder in path.parents)

    return "" if is_ours else why_repository(path)


def why_repository(path: pathlib.Path) -> str:
    if path.name == ".git" or (path / ".git").exists():
        return "a repository or worktree root"

    return "a folder of repositories" if any(path.glob("*/.git")) else ""


def problem(command: Command, made: set[pathlib.Path]) -> str:
    for target in targets(command):
        if not target or UNKNOWN in target:
            continue

        folder = re.sub(r"(^|/)(\.?\*+)$", r"\1", target) or "."
        resolved = place(command.directory, folder)

        if reason := why_protected(resolved, made):
            return f"{target} is {reason} ({resolved}). Delete only paths you created; ask the user to remove this."

    return ""
