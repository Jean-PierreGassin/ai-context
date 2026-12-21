import re
from collections.abc import Iterator

from style_rules.patterns import NESTED
from style_rules.source import Hit, SourceFile


def unnamed_arguments(file: SourceFile) -> Iterator[Hit]:
    if not re.search(r"(?<!\.blade)\.php$", file.path):
        return

    code = file.lexed.code
    signatures = re.findall(rf"\bfunction\s+&?(\w+)\s*\(({NESTED})\)", code)
    own = {name.lower() for name, given in signatures if given.strip() and "..." not in given}

    for call in re.finditer(r"\$this->(\w+)\((?!\s*(?:\w+\s*:(?!:)|\.\.\.|\)))", code):
        number = file.line_at(call.start())

        if call[1].lower() in own and number in file.added:
            yield number, "unnamed argument to the class's own method (name it, such as genre(input: $input))"
