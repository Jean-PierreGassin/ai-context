import contextlib
import os
import pathlib
import shutil
import tempfile
from collections.abc import Iterator

from changes import added_lines, git, last_commit, root_of, try_git, untracked_files


@contextlib.contextmanager
def untracked_in_index(root: str) -> Iterator[None]:
    before = os.environ.copy()
    index = pathlib.Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "index").strip())

    with tempfile.TemporaryDirectory() as folder:
        os.environ["GIT_INDEX_FILE"] = str(pathlib.Path(folder, "index"))

        if index.is_file():
            shutil.copy(index, os.environ["GIT_INDEX_FILE"])

        try:
            try_git(root, "add", "--intent-to-add", "--", *untracked_files(root))
            yield
        finally:
            os.environ.clear()
            os.environ.update(before)


def untracked_lines(repo: str) -> dict[str, dict[int, str]]:
    root = root_of(repo)
    files = set(untracked_files(root))

    with untracked_in_index(root):
        added = added_lines(root, last_commit(root))

    return {path: lines for path, lines in added.items() if path in files}
