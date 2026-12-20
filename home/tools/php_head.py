import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile


def renamed(root: pathlib.Path) -> dict[str, str]:
    status = subprocess.run(
        ["git", "diff", "-M", "--name-status", "HEAD"], cwd=root, capture_output=True, text=True, check=False
    )
    pairs = re.findall(r"^R\d*\t(.+)\t(.+)$", status.stdout, re.MULTILINE)

    return {new: old for old, new in pairs}


def new_since_head(root: pathlib.Path, command: list[str], files: list[str], found: list, analyse) -> list:
    moves = renamed(root)
    tracked = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "HEAD"], cwd=root, capture_output=True, text=True, check=False
    ).stdout.splitlines()
    before = [moves.get(path, path) for path in files if moves.get(path, path) in tracked]

    if not (found and before):
        return found

    head = pathlib.Path(tempfile.gettempdir()).resolve() / f"php-head-{hashlib.sha256(bytes(root)).hexdigest()[:12]}"
    folder = str(head)
    shutil.rmtree(head, ignore_errors=True)
    head.mkdir()

    try:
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

        try:
            known = {(path, text) for path, _, text in analyse(head, "phpstan", moved, before)}
        except SystemExit:
            print("php_lint: phpstan could not run on HEAD, so errors on old lines may be old ones", file=sys.stderr)
            return found
    finally:
        shutil.rmtree(head, ignore_errors=True)

    return [each for each in found if (moves.get(each[0], each[0]), each[2]) not in known]
