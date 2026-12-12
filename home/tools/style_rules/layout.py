import re
from collections.abc import Iterator

from changes import try_git
from style_rules.source import Hit, SourceFile


def packed_json(file: SourceFile) -> Iterator[Hit]:
    if not re.search(r"^(?!.*\b(?:fixtures|testdata)/).*\.json[c5]?$", file.path):
        return

    formatters = [f":/*{name}*" for name in ("prettierrc", "prettier.config.", "biome.json", "oxfmtrc", "dprint.json")]
    row = r"\[[^{}]*\]" if try_git(file.repo, "ls-files", "--", *formatters) else r"\[[\d\s,.eE+-]*\]"
    code = re.sub(rf"{row}|\{{\s*\}}", lambda found: "_" + "\n" * found[0].count("\n"), file.lexed.code)

    for number, line in file.added_in(code):
        if re.search(r"[\[{,]\s*\S|\S\s*[\]}]", line):
            yield number, "JSON packed on a line (one entry per line)"
