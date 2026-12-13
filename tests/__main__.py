import concurrent.futures
import pathlib
import subprocess
import sys
import unittest

FOLDER = pathlib.Path(__file__).resolve().parent


def names(suite: unittest.TestSuite) -> list[str]:
    return [name for part in suite for name in (names(part) if isinstance(part, unittest.TestSuite) else [part.id()])]


def run(name: str) -> tuple[str, int, str]:
    command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(FOLDER), "-k", f"*{name}"]
    done = subprocess.run(command, cwd=FOLDER.parent, capture_output=True, text=True, check=False)

    return name, done.returncode, done.stdout + done.stderr


def main() -> int:
    loader = unittest.TestLoader()
    found = names(loader.discover(str(FOLDER)))
    wanted = [name for name in found if not sys.argv[1:] or any(part in name for part in sys.argv[1:])]

    if loader.errors or not wanted:
        print(*loader.errors or ["no such test"], sep="\n")
        return 1

    with concurrent.futures.ThreadPoolExecutor() as pool:
        failed = [(name, output) for name, code, output in pool.map(run, wanted) if code]

    for name, output in failed:
        print(f"## {name}\n{output}")

    print(f"{len(wanted)} tests, {len(failed)} failed")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
