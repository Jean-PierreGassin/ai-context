import difflib
import fnmatch
import json
import os
import pathlib
import re
import subprocess
import tomllib
from collections import Counter

HOME = pathlib.Path.home()
SETTINGS = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "agents"
STATE = pathlib.Path(os.environ.get("XDG_STATE_HOME", HOME / ".local" / "state")) / "agents"
HUNK = re.compile(r"^@@ -\S+ \+(\d+)")


def git(repo: str, *arguments: str) -> str:
    plain_output = ("core.quotePath=false", "color.ui=false", "diff.noprefix=false", "diff.mnemonicPrefix=false")
    settings = [part for setting in plain_output for part in ("-c", setting)]

    return subprocess.run(
        ["git", "-C", repo, *settings, *arguments], capture_output=True, text=True, errors="replace", check=True
    ).stdout


def try_git(repo: str, *arguments: str) -> str:
    try:
        return git(repo, *arguments).strip()
    except (subprocess.CalledProcessError, OSError, ValueError):
        return ""


def output_of(command: list[str], directory: str = ".") -> str:
    try:
        return subprocess.run(command, cwd=directory, capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError, ValueError):
        return ""


def hook_answer(**permission: str) -> str:
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **permission}})


def agents() -> dict[str, dict]:
    return tomllib.loads(pathlib.Path(__file__).with_name("agents.toml").read_text())


def matches_any(files: list[str], patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(file, pattern) for file in files for pattern in patterns)


def is_test(path: str) -> bool:
    return bool(
        re.search(r"(^|/)(([Tt]ests?|__tests__|[Ss]pecs?)/|test_[^/]*$)", path)
        or re.search(r"(Tests?\.\w+|_test\.\w+|_spec\.rb|\.(test|spec)\.\w+)$", path)
    )


def root_of(repo: str) -> str:
    return try_git(repo, "rev-parse", "--show-toplevel")


def last_commit(repo: str) -> str:
    base = os.environ.get("AI_CONTEXT_BASE", "HEAD")

    return try_git(repo, "rev-parse", "-q", "--verify", base) or "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def merge_base(repo: str, base: str = "") -> str:
    trunks = ("origin/HEAD", "origin/main", "origin/master", "main", "master")

    for candidate in [base] if base else trunks:
        if found := try_git(repo, "merge-base", candidate, "HEAD"):
            return found

    raise SystemExit(f"no common commit with {base or 'a trunk branch'} in {repo}")


def repository(repo: str, name: str = "origin") -> str:
    url = try_git(repo, "remote", "get-url", name) or name
    remote = re.search(r"([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)

    return remote[1].lower() if remote else pathlib.Path(root_of(repo)).name.lower()


def checkouts() -> list[str]:
    folders = [path for path in HOME.iterdir() if path.is_dir() and path.name[0] != "." and path.name != "Library"]
    found = [path.parent for folder in folders for pattern in (".git", "*/.git") for path in folder.glob(pattern)]

    return sorted(map(str, found))


def setting(name: str) -> list[str]:
    path = SETTINGS / name
    lines = path.read_text().splitlines() if path.is_file() else []

    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def untracked_files(repo: str) -> list[str]:
    listing = git(repo, "ls-files", "--others", "--exclude-standard", "--full-name", "-z", ":/")

    return [path for path in listing.split("\0") if path]


def changed_files(repo: str, base: str) -> list[str]:
    tracked = git(repo, "diff", "--name-only", "--no-renames", "-z", base).split("\0")

    return sorted({path for path in [*tracked, *untracked_files(repo)] if path})


def added_lines(repo: str, base: str) -> dict[str, dict[int, str]]:
    diff = git(repo, "diff", "--no-ext-diff", "--no-color", "--src-prefix=a/", "--dst-prefix=b/", "-U0", base)
    added: dict[str, dict[int, str]] = {}
    path, number, in_header = "", 0, False

    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, in_header = "", True
        elif in_header and line.startswith("+++ b/"):
            path = line.removeprefix("+++ b/").removesuffix("\t")
        elif hunk := HUNK.match(line):
            number, in_header = int(hunk[1]), False
        elif line.startswith("+") and path and not in_header:
            added.setdefault(path, {})[number] = line[1:]
            number += 1

    return added


def rewritten_lines(before: str, after: str) -> set[int]:
    old, new = before.split("\n"), after.split("\n")
    lost, gained = Counter(old) - Counter(new), Counter(new) - Counter(old)
    opcodes = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    rewritten: set[int] = set()

    for _, start, end, first, last in [opcode for opcode in opcodes if opcode[0] != "equal"]:
        rewritten |= {number for number in range(start + 1, end + 1) if old[number - 1] in lost}

        if any(line in gained for line in new[first:last]):
            rewritten |= set(range(min(start + 1, end), max(end, start + 1) + 1))

    return rewritten


def untracked_lines(repo: str) -> dict[str, dict[int, str]]:
    root = pathlib.Path(root_of(repo))
    files = {path: root / path for path in untracked_files(repo) if (root / path).is_file()}

    return {path: dict(enumerate(file.read_text(errors="replace").splitlines(), 1)) for path, file in files.items()}
