import re
from collections.abc import Iterator

from style_rules.source import Hit, SourceFile


def trim_mismatches(file: SourceFile) -> Iterator[Hit]:
    if not file.path.endswith(".php") or not re.search(r"(?<![\w>:$])trim\(", file.lexed.code):
        return

    for number, text in file.added_in(file.lexed.text):
        if re.search(r"\bTRIM\s*\(", text) and not re.search(r"\bTRIM\s*\(\s*(?:BOTH|LEADING|TRAILING)\b", text):
            yield (
                number,
                "MySQL TRIM() strips only spaces, but PHP trim() also strips tabs and newlines (strip the same characters on both sides)",
            )
