import fnmatch
import re
from collections.abc import Iterator
from itertools import accumulate

from changes import repository, setting
from style_rules.source import SCRIPT_FILES, Hit, SourceFile

GENERIC = "data|result|item|value|handler|manager"


def allowed_names(file: SourceFile) -> set[str]:
    rules = [line.split()[1:3] for line in setting("style-check") if re.match(r"allow-name\s+\S+\s+\S", line)]
    name = repository(file.repo) if rules else ""

    return {word for word, glob in rules if fnmatch.filter((name, name.split("/")[-1]), glob.lower())}


def innermost_bracket(code: str) -> str:
    opened = []

    for bracket in re.findall(r"[(\[{}\])]", code):
        if bracket in "([{":
            opened.append(bracket)
        elif opened:
            opened.pop()

    return opened[-1] if opened else "-"


def generic_names(file: SourceFile) -> Iterator[Hit]:
    declarations = {
        ".php": r"^\s*\$({generic})\s*=(?![=>])",
        ".rs": r"\blet\s+(?:mut\s+)?({generic})\s*[:=]",
        ".go": r"^(?!.*:=\s*range\b)(?:.*[\s,])?({generic})\s*(?:,\s*\w+\s*)?:=|\bvar\s+({generic})\b",
        ".py": r"^\s*({generic})\s*(?::[^=\n]+)?=(?!=)",
        ".swift": r"\b(?:let|var)\s+({generic})\b",
        (".sh", ".bash", ".zsh"): r"^\s*(?:local\s+)?({generic})=",
        SCRIPT_FILES: r"\b(?:const|let|var)\s+({generic})\b",
    }
    pattern = next((found for suffix, found in declarations.items() if file.path.endswith(suffix)), None)
    words = "|".join(word for word in GENERIC.split("|") if word not in allowed_names(file)) if pattern else ""

    if not words or file.path.endswith(".blade.php"):
        return

    starts = [0, *accumulate(len(line) + 1 for line in file.lexed.code.split("\n"))]

    for number, code in file.added_in(file.lexed.code):
        found = re.search(pattern.format(generic=words), code, re.MULTILINE)
        before = file.lexed.code[: starts[number - 1] + found.start()] if found else ""

        if found and innermost_bracket(before) not in "([":
            yield number, "generic name (name what it holds)"
