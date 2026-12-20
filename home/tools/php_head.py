import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

from untracked import untracked_in_index


def renamed(root: pathlib.Path) -> dict[str, str]:
    with untracked_in_index(str(root)):
        status = subprocess.run(
            ["git", "diff", "-M", "--name-status", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    pairs = re.findall(r"^R\d*\t(.+)\t(.+)$", status.stdout, re.MULTILINE)

    return {new: old for old, new in pairs}


def is_running(name: str) -> bool:
    try:
        os.kill(int(name), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError):
        return True

    return True


def fresh_folder(root: pathlib.Path) -> pathlib.Path:
    runs = pathlib.Path(tempfile.gettempdir()).resolve() / f"php-head-{hashlib.sha256(bytes(root)).hexdigest()[:12]}"
    runs.mkdir(exist_ok=True)

    for stale in [each for each in runs.iterdir() if not is_running(each.name)]:
        shutil.rmtree(stale, ignore_errors=True)

    head = runs / str(os.getpid())
    head.mkdir()

    return head


def head_command(root: pathlib.Path, head: pathlib.Path, command: list[str]) -> list[str]:
    folder = str(head)
    index = {**os.environ, "GIT_INDEX_FILE": str(head / ".index")}
    subprocess.run(["git", "read-tree", "HEAD"], cwd=root, env=index, check=True)
    subprocess.run(["git", "checkout-index", "-a", f"--prefix={folder}/"], cwd=root, env=index, check=True)

    configs = subprocess.run(
        ["git", "ls-files", "--others", "--", "*.neon", "*.neon.dist", "*.dist.neon", ":!vendor"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()

    for path in configs:
        (head / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / path, head / path)

    if not (head / "vendor").exists():
        (head / "vendor").symlink_to(root / "vendor")

    config = pathlib.Path(command[command.index("-c") + 1])
    (head / ".head.neon").write_text(config.read_text().replace(str(root), folder))
    moved = [command[0], *(word.replace(str(root), folder) for word in command[1:])]
    moved[moved.index(str(config))] = str(head / ".head.neon")

    return moved


def new_since_head(root: pathlib.Path, command: list[str], files: list[str], found: list, analyse) -> list:
    moves = renamed(root)
    tracked = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "HEAD"], cwd=root, capture_output=True, text=True, check=False
    ).stdout.splitlines()
    before = [moves.get(path, path) for path in files if moves.get(path, path) in tracked]
    skipped = "php_lint: phpstan could not run on HEAD, so errors on old lines were not checked"

    if not (found and before):
        return found

    head = fresh_folder(root)

    try:
        known = Counter(
            (path, text) for path, _, text in analyse(head, "phpstan", head_command(root, head, command), before)
        )
    except SystemExit:
        print(skipped, file=sys.stderr)
        return []
    finally:
        shutil.rmtree(head, ignore_errors=True)

    pairs = [(moves.get(path, path), text) for path, _, text in found]
    now = Counter(pairs)

    return [each for each, pair in zip(found, pairs, strict=True) if now[pair] > known[pair]]
