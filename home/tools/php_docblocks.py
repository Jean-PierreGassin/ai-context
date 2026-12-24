import pathlib
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Callable

from changes import is_test
from style_rules.source import SourceFile

Finding = tuple[str, int, str]


def new_docblocks(file: SourceFile) -> list[range]:
    method = r"\s*(?:#\[[^\n]*\]\s*)*(?:(?:final|abstract|public|protected|private|static)\s+)*function\s+&?\w"
    found = []

    for first, comment in file.lexed.comments:
        lines = range(first, first + comment.count("\n") + 1)
        tags = set(re.findall(r"^[\s/*]*@([\w-]+)", comment, re.MULTILINE))
        is_on_method = re.match(method, "\n".join(file.lines[lines.stop - 1 :]))
        is_new = all(number in file.added for number in lines)

        if comment.startswith("/**") and is_new and is_on_method and tags and tags <= {"param", "return", "throws"}:
            found.append(lines)

    return found


def is_missed(docblocks: list[range], file: SourceFile, found: list[Finding], analyse: Callable) -> bool:
    blank = {number for lines in docblocks for number in lines}

    with tempfile.NamedTemporaryFile("w", suffix=".php") as edited:
        edited.write("\n".join("" if number in blank else line for number, line in enumerate(file.lines, 1)))
        edited.flush()
        without = analyse("--tmp-file", edited.name, "--instead-of", file.real)

    named = Counter((file.real if pathlib.Path(path).is_absolute() else path, *rest) for path, *rest in without)

    return bool(named - Counter(found))


def needless_in(file: SourceFile, docblocks: list[range], found: list[Finding], analyse: Callable) -> list[range]:
    if not is_missed(docblocks, file, found, analyse):
        return docblocks

    needless = []

    for lines in docblocks if len(docblocks) > 1 else []:
        needless += [] if is_missed([*needless, lines], file, found, analyse) else [lines]

    return needless


def needless_docblocks(
    root: pathlib.Path, added: dict[str, dict[int, str]], found: list[Finding], analyse: Callable
) -> list[Finding]:
    paths = [path for path in added if path.endswith(".php") and not is_test(path) and (root / path).is_file()]
    files = [SourceFile(str(root), "", path, added[path]) for path in paths]
    waiting = [(file, docblocks) for file in files if (docblocks := new_docblocks(file))]
    needless = []

    try:
        while waiting:
            file, docblocks = waiting[0]
            needless += [(file.real, lines.start) for lines in needless_in(file, docblocks, found, analyse)]
            waiting.pop(0)
    except SystemExit:
        skipped = ", ".join(file.real for file, _ in waiting)
        print(f"php_lint: docblock check skipped for {skipped}, PHPStan gave no answer", file=sys.stderr)

    return [(path, line, "method docblock that PHPStan passes without (delete it)") for path, line in needless]
