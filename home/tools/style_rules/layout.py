import pathlib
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


def readme_shape(file: SourceFile) -> Iterator[Hit]:
    is_rewritten = len(file.added) * 2 > len(file.lines)

    if file.path.lower() != "readme.md" or not is_rewritten:
        return

    opening, *sections = re.split(r"^##\s+", file.prose, flags=re.MULTILINE)
    headings = "\n".join(section.split("\n")[0] for section in sections)
    has_license = any(pathlib.Path(file.repo).glob("LICEN[SC]E*"))
    title = file.prose + str(re.findall("<h1|<img", file.source))
    plain = re.sub(r"(?m)^#.*|\[[^\]\n]*?(?=  |$)", "", opening)
    parts = (
        ("a title", r"^#\s+\S|^==|<h1|<img", title),
        ("a sentence on what it does", r"\b(?:\w+\W+){2}\w", plain),
        ("a section on how to start", r"(?i)install|set ?up|start|\b(us(e|age|ing)|run(ning)?)\b|local dev", headings),
        ("a licence section", r"(?i)licen[sc]e", headings if has_license else "licence"),
    )

    for part, pattern, text in parts:
        if not re.search(pattern, text, re.MULTILINE):
            yield min(file.added), f"README without {part}"
