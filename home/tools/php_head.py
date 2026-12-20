import hashlib
import json
import pathlib
import re
import subprocess
from collections import Counter

from untracked import untracked_in_index


def git(root: pathlib.Path, *arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True, check=False).stdout


def renamed(root: pathlib.Path) -> dict[str, str]:
    with untracked_in_index(str(root)):
        status = git(root, "diff", "-M", "--name-status", "HEAD")
    pairs = re.findall(r"^R\d*\t(.+)\t(.+)$", status, re.MULTILINE)

    return {new: old for old, new in pairs}


def new_since_head(root: pathlib.Path, command: list[str], files: list[str], found: list, old_lines: list) -> list:
    kept_files = 2000
    digest_length = 12
    config = pathlib.Path(command[command.index("-c") + 1])
    flavour = hashlib.sha256(config.read_bytes()).hexdigest()[:digest_length]
    store = config.parent / "findings-by-blob.json"
    seen = json.loads(store.read_text()) if store.is_file() else {}
    present = [path for path in files if (root / path).is_file()]
    blobs = git(root, "hash-object", "--", *present).split() if present else []

    for path, blob in zip(present, blobs, strict=True):
        seen.pop(f"{blob}:{flavour}", None)
        seen[f"{blob}:{flavour}"] = [text for each_path, _, text in found if each_path == path]

    store.write_text(json.dumps(dict(list(seen.items())[-kept_files:])))
    moves = renamed(root)
    listed = git(root, "ls-tree", "HEAD", "--", *moves.values(), *files)
    heads = dict(re.findall(r"^\S+ blob (\S+)\t(.+)$", listed, re.MULTILINE))
    at_head = {path: seen.get(f"{blob}:{flavour}") for blob, path in heads.items()}
    pairs = [(moves.get(path, path), text) for path, _, text in old_lines]
    known = Counter((path, text) for path, texts in at_head.items() for text in texts or [])
    now = Counter(pairs)

    return [
        each
        for each, (path, text) in zip(old_lines, pairs, strict=True)
        if at_head.get(path) is not None and now[path, text] > known[path, text]
    ]
