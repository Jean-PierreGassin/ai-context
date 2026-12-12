import pathlib
import re
import subprocess
import sys

from changes import changed_files, git, merge_base, root_of


def is_test(path: str) -> bool:
    folders = r"(^|/)(tests?|__tests__|specs?)/"
    names = r"(^|/)test_[^/]*$|(Test\.php|_test\.\w+|_spec\.rb|\.(test|spec)\.\w+)$"

    return bool(re.search(f"{folders}|{names}", path))


def put(path: pathlib.Path, content: bytes | None, mode: int = 0o644) -> None:
    if content is None:
        path.unlink(missing_ok=True)
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(mode)


def at_commit(root: str, commit: str, path: str) -> tuple[bytes | None, int]:
    shown = subprocess.run(["git", "-C", root, "show", f"{commit}:{path}"], capture_output=True, check=False)
    is_program = git(root, "ls-tree", commit, "--", path).startswith("100755")

    return shown.stdout if shown.returncode == 0 else None, 0o755 if is_program else 0o644


def main(test_command: list[str]) -> int:
    root = root_of(".")
    base = merge_base(root)
    files = {path: pathlib.Path(root, path) for path in changed_files(root, base) if not is_test(path)}
    current = {
        path: (file.read_bytes(), file.stat().st_mode) if file.is_file() else (None,) for path, file in files.items()
    }

    if not test_command or not files:
        print("usage: prove_tests.py <test command>, on a branch that changes more than tests")
        return 2

    if subprocess.run(test_command, check=False).returncode != 0:
        print("not proven: the tests fail with the change too")
        return 1

    try:
        for path, file in files.items():
            put(file, *at_commit(root, base, path))

        result = subprocess.run(test_command, check=False)
    finally:
        for path, file in files.items():
            put(file, *current[path])

    if result.returncode == 0:
        print("not proven: the tests pass without the change")
        return 1

    print("proven: the tests fail without the change")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
