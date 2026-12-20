import pathlib
import re
from collections.abc import Iterator

from changes import is_test, try_git
from style_rules.source import Hit, SourceFile


def database_unit_tests(file: SourceFile) -> Iterator[Hit]:
    unit = re.match(r"(.*?\btests/)Unit/.*Test\.php$", file.path)
    database = (
        r"\b\w+::factory\(|\bassertDatabase\w*\(|\bassertModel(?:Exists|Missing)\(|\bDB::|\b(?:Lazily)?RefreshDatabase\b"
        r"|\bDatabaseTransactions\b|\bDatabaseMigrations\b"
    )
    used = [number for number, line in file.added_in(file.lexed.code) if re.search(database, line)] if unit else []

    if used:
        suites = pathlib.Path(file.repo) / unit[1]
        suite = "Integration" if (suites / "Integration").is_dir() else "Feature"
        yield used[0], f"database test in tests/Unit (a test that uses the database goes under tests/{suite})"


def unmirrored_tests(file: SourceFile) -> Iterator[Hit]:
    test = re.match(r"(?:.*?/)?tests/[^/]+/((?:[^/]+/)*)(\w+)Test\.php$", file.path)

    if not test or not file.is_new:
        return

    sources = [
        path
        for path in try_git(file.repo, "ls-files", f"*/{test[2]}.php").splitlines()
        if not re.search(r"(?:^|/)(?:tests|vendor)/", path)
    ]
    folders = pathlib.PurePosixPath(sources[0]).parts[1:-1] if len(sources) == 1 else None
    mirrored = pathlib.PurePosixPath(test[1]).parts

    if folders is not None and not (folders[-len(mirrored) :] == mirrored if mirrored else not folders):
        yield 1, f"test outside its source's path (mirror {sources[0]} under the suite)"


def generic_folders(file: SourceFile) -> Iterator[Hit]:
    folder = re.match(r"(.*?(?:^|/)(?i:utils|services|common|helpers))/[^/]+$", file.path)
    is_used = folder and try_git(file.repo, "ls-tree", "--name-only", file.base, "--", f"{folder[1]}/")
    nuxt = re.match(r"(|.*?/)((?:app/|server/)?)utils/[^/]+$", file.path)
    apps = {nuxt[1], nuxt[1] + nuxt[2]} if nuxt else set()
    is_auto_imported = any(next((pathlib.Path(file.repo) / app).glob("nuxt.config.*"), None) for app in apps)

    if folder and not is_test(file.path) and not is_used and not is_auto_imported and file.is_new:
        yield 1, "new file in a new utils/services/common/helpers folder (put it with its feature)"
