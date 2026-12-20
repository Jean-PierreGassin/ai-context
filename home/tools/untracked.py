import contextlib
import os
import pathlib
import shutil
import subprocess
import tempfile
from collections.abc import Iterator

from changes import added_lines, git, last_commit, root_of, try_git, untracked_files, untracked_lines


@contextlib.contextmanager
def untracked_in_index(root: str) -> Iterator[None]:
    before = os.environ.copy()
    index = pathlib.Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "index").strip())

    with tempfile.TemporaryDirectory() as folder:
        os.environ["GIT_INDEX_FILE"] = str(pathlib.Path(folder, "index"))

        if index.is_file():
            shutil.copy(index, os.environ["GIT_INDEX_FILE"])

        try:
            files = [path for path in untracked_files(root) if pathlib.Path(root, path).is_file()]
            try_git(root, "add", "--intent-to-add", "--", *files)
            yield
        finally:
            os.environ.clear()
            os.environ.update(before)


def written_lines(repo: str) -> dict[str, dict[int, str]]:
    root = root_of(repo)
    lines = untracked_lines(root)

    try:
        with untracked_in_index(root):
            moved = git(root, "diff", "-M", "--name-only", "--diff-filter=R", "HEAD").splitlines()
            added = added_lines(root, last_commit(root))
    except subprocess.CalledProcessError:
        return lines

    return lines | {path: added.get(path, {}) for path in moved if path in lines}
