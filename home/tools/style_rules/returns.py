import re
from collections.abc import Iterator

from changes import try_git
from style_rules.functions import functions_in
from style_rules.source import Hit, SourceFile


def returns_by_function(file: SourceFile) -> dict[str, list[int]]:
    functions = functions_in(file)
    passes_up = [
        block
        for block in file.blocks
        if file.path.endswith(".go") and re.fullmatch(r"(?:if\s+)?err\s*!=\s*nil", block.header)
    ]
    returns = [
        found.start()
        for found in re.finditer(r"(?<![$>\w])return\b", file.lexed.code)
        if not any(block.opening < found.start() < block.closing for block in passes_up)
    ]
    owners = [[block for block in functions if block.opening < start < block.closing][-1:] for start in returns]

    return {
        f"{block.header}#{block.first}": [
            file.line_at(start) for start, owner in zip(returns, owners, strict=True) if owner == [block]
        ]
        for block in functions
    }


def many_returns(file: SourceFile) -> Iterator[Hit]:
    maximum_returns = 3
    now = {key: lines for key, lines in returns_by_function(file).items() if len(lines) > maximum_returns}
    before = try_git(file.repo, "show", f"{file.base}:{file.path}") if now else ""
    earlier = returns_by_function(SourceFile(file.repo, file.base, file.path, {}, before)) if before else {}
    counted = {key.rsplit("#", 1)[0]: len(lines) for key, lines in earlier.items()}

    advice = "function with more than 3 returns (merge the branches or split the function)"

    for key, lines in now.items():
        header, first = key.rsplit("#", 1)
        yield from (
            [(int(first), advice)] if len(lines) > counted.get(header, 0) and set(lines) & set(file.added) else []
        )
