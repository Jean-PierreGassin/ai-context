import re
from collections.abc import Iterator

from style_rules.patterns import NESTED
from style_rules.source import Hit, SourceFile


def argument_starts(code: str, opening: int) -> Iterator[int]:
    depth = 0
    is_next = False

    for at in range(opening, len(code)):
        depth -= code[at] in ")]}"

        if depth == 0 and at > opening:
            return

        if is_next and not code[at].isspace():
            yield at
            is_next = False

        depth += code[at] in "([{"
        is_next = is_next or at == opening or (depth == 1 and code[at] == ",")


def unnamed_arguments(file: SourceFile) -> Iterator[Hit]:
    if not re.search(r"(?<!\.blade)\.php$", file.path):
        return

    code = file.lexed.code
    signatures = re.findall(rf"\bfunction\s+&?(\w+)\s*\(({NESTED})\)", code)
    own = {name.lower() for name, given in signatures if given.strip() and "..." not in given}
    named = re.compile(r"\w+\s*:(?!:)|\.\.\.")

    for call in re.finditer(r"\$this->(\w+)\(", code):
        starts = argument_starts(code, call.end() - 1) if call[1].lower() in own else ()
        numbers = {file.line_at(start) for start in starts if not named.match(code, start)}

        for number in numbers & file.added.keys():
            yield number, "unnamed argument to the class's own method (name it, such as genre(input: $input))"
