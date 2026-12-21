import re
from collections.abc import Iterable, Iterator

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
    before = try_git(file.repo, "show", f"{file.base}:{file.real}") if now else ""
    earlier = returns_by_function(SourceFile(file.repo, file.base, file.path, {}, before)) if before else {}
    counted = {key.rsplit("#", 1)[0]: len(lines) for key, lines in earlier.items()}

    advice = "function with more than 3 returns (merge the branches or split the function)"

    for key, lines in now.items():
        header, first = key.rsplit("#", 1)
        yield from (
            [(int(first), advice)] if len(lines) > counted.get(header, 0) and set(lines) & set(file.added) else []
        )


def is_python_union(code: str) -> bool:
    annotation = re.search(r"->\s*(.+?)\s*:(?=\s|$)", code)
    flat, before = re.sub(r"\btyping\.", "", annotation[1]) if annotation else "", ""

    while flat != before:
        flat, before = re.sub(r"\[[^\[\]]*\]", "_", flat), flat

    return bool(re.fullmatch(r"(?:Optional|Union)_|Any|.*\|.*", flat))


def is_wide(path: str, code: str) -> bool:
    if path.endswith(".py"):
        return is_python_union(code)

    return bool(
        re.search(
            r"(?:\bfunction\b[^;{]*|^\s*)\)\s*:\s*(?:\?\s*[\w\\]|mixed\b|\??[\w\\]+(?:\s*\|\s*\??[\w\\]+)+)", code
        )
    )


def wide_signatures(file: SourceFile, numbers: Iterable[int]) -> dict[str, int]:
    code_lines = file.lexed.code.split("\n")
    found = {}

    for number in (number for number in numbers if is_wide(file.path, code_lines[number - 1])):
        start = max((at for at in range(number) if re.search(r"\b(?:function|fn|def)\b", code_lines[at])), default=0)
        name = re.search(r"\b(?:function\s+&?|def\s+)(\w+)", code_lines[start])
        above = file.lines[:start]
        kept = next(
            (at for at, line in enumerate(reversed(above)) if not re.match(r"\s*(?:[@#)\]]|.*[,(\[]\s*$)", line)), 0
        )
        context = "\n".join([*above[len(above) - kept :], file.lines[start]])
        parent = re.search(
            r"#\[\\?Override\b|@(?:typing(?:_extensions)?\.)?override\b|\bfunction\s+&?__\w+|\bdef\s+__\w+__\b", context
        )

        if name and not parent:
            found[name[1]] = number

    return found


def wide_returns(file: SourceFile) -> Iterator[Hit]:
    now = wide_signatures(file, file.added) if re.search(r"(?<!\.blade)\.(?:php|py)$", file.path) else {}
    before = try_git(file.repo, "show", f"{file.base}:{file.real}") if now else ""
    earlier = SourceFile(file.repo, file.base, file.path, {}, before)
    was_wide = wide_signatures(earlier, range(1, len(earlier.lines) + 1)) if before else {}
    advice = "return one type, such as a result object or enum that callers check instead"
    marker = "@override" if file.path.endswith(".py") else "#[\\Override]"

    for name, number in now.items():
        if name not in was_wide:
            yield number, f"nullable, union or mixed return type ({advice}; mark a parent's signature {marker})"
