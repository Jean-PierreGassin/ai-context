import pathlib
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from changes import is_test
from style_rules.source import SourceFile

Finding = tuple[str, int, str]


@dataclass(frozen=True)
class Docblock:
    lines: range
    method: str
    last: int


def new_docblocks(file: SourceFile) -> list[Docblock]:
    method = r"\s*(?:#\[[^\n]*\]\s*)*(?:(?:final|abstract|public|protected|private|static)\s+)*function\s+&?(\w+)"
    found = []

    for first, comment in file.lexed.comments:
        lines = range(first, first + comment.count("\n") + 1)
        tags = set(re.findall(r"^[\s/*]*@([\w-]+)", comment, re.MULTILINE))
        header = re.match(method, "\n".join(file.lines[lines.stop - 1 :]))
        is_new = all(number in file.added for number in lines)

        if comment.startswith("/**") and is_new and header and tags and tags <= {"param", "return", "throws"}:
            named = lines.stop + header[0].count("\n")
            bodies = [block.last for block in file.blocks if lines.stop <= block.first <= named]
            found.append(Docblock(lines, header[1], max(bodies, default=named)))

    return found


def callers(root: pathlib.Path, path: str, docblocks: list[Docblock], files: list[str]) -> list[str]:
    called = "|".join(re.sub(r"^scope(?=[A-Z])", "", each.method) for each in docblocks)
    others = [each for each in files if each != path]

    return [each for each in others if re.search(rf"(?i)\b({called})\b", (root / each).read_text(errors="replace"))]


def not_needed(docblocks: list[Docblock], path: str, lost: Counter[Finding]) -> list[Docblock]:
    owners = [
        next((each for each in docblocks if file == path and each.lines.start <= line <= each.last), None)
        for file, line, _ in lost
    ]

    return [] if None in owners else [each for each in docblocks if each not in owners]


def needless_docblocks(
    root: pathlib.Path, added: dict[str, dict[int, str]], found: list[Finding], analyse: Callable
) -> list[Finding]:
    files = [path for path in added if path.endswith(".php") and (root / path).is_file()]
    needless = []

    for path in [path for path in files if not is_test(path)]:
        file = SourceFile(str(root), "", path, added[path])
        docblocks = new_docblocks(file)
        blank = {number for each in docblocks for number in each.lines}

        if not docblocks:
            continue

        with tempfile.NamedTemporaryFile("w", suffix=".php") as edited:
            edited.write("\n".join("" if number in blank else line for number, line in enumerate(file.lines, 1)))
            edited.flush()
            swap = ["--tmp-file", edited.name, "--instead-of", path]

            try:
                without = analyse(swap, [path, *callers(root, path, docblocks, files)])
            except SystemExit:
                print(f"php_lint: docblock check skipped for {path}, PHPStan gave no answer", file=sys.stderr)
                break

        needless += [
            (path, each.lines.start) for each in not_needed(docblocks, path, Counter(without) - Counter(found))
        ]

    return [(path, line, "method docblock that PHPStan passes without (delete it)") for path, line in needless]
