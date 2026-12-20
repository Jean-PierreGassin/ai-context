import re
from collections.abc import Iterator

from style_rules.blocks import Block
from style_rules.lexer import collapsed
from style_rules.patterns import MODEL
from style_rules.source import SCRIPT_FILES, Hit, SourceFile
from style_rules.values import INLINE, is_filled_later, numbers_to_name, uses_of


def functions_in(file: SourceFile, suffix: str = "") -> list[Block]:
    return [block for block in file.blocks if block.kind == "function" and file.path.endswith(suffix)]


def deep_nesting(file: SourceFile) -> Iterator[Hit]:
    maximum_depth = 3
    flagged = set()

    for block in file.blocks:
        levels = [outer for outer in (block, *block.ancestors) if outer.kind in ("control", "continuation")]
        is_too_deep = block.kind == "control" and len(levels) > maximum_depth

        if is_too_deep and block.first in file.added and not flagged.intersection(levels):
            flagged.add(block)
            yield block.first, "nested over 3 control levels (return early or extract a function)"


def long_functions(file: SourceFile) -> Iterator[Hit]:
    maximum_lines = 50

    for block in functions_in(file):
        length = block.last - block.first + 1
        added = sum(block.first <= number <= block.last for number in file.added)

        if added and length - added <= maximum_lines < length:
            yield block.first, "function over 50 lines (split it into named steps)"


def else_after_exit(file: SourceFile) -> Iterator[Hit]:
    for block in file.blocks:
        if block.will_exit and block.else_line in file.added:
            yield block.else_line, "else after an early exit (drop the else and dedent its body)"


def many_returns(file: SourceFile) -> Iterator[Hit]:
    maximum_returns = 3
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

    for block in functions:
        owned = [file.line_at(start) for start, owner in zip(returns, owners, strict=True) if owner == [block]]

        if len(owned) > maximum_returns and set(owned) & set(file.added):
            yield block.first, "function with more than 3 returns"


def logs_in_execute(file: SourceFile) -> Iterator[Hit]:
    executes = [
        block for block in functions_in(file, "Action.php") if re.search(r"\bfunction execute\s*\(", block.header)
    ]

    for number, line in file.added_in(file.lexed.code):
        if re.search(r"\bLog::", line) and any(block.first <= number <= block.last for block in executes):
            yield number, "Log call in execute (give it its own named method)"


def counters_on_models(file: SourceFile) -> Iterator[Hit]:
    for block in functions_in(file) if re.search(MODEL, file.lexed.code) else []:
        counter = re.search(
            r"\bfunction\s+(?:in|de)crement[A-Z]|\$this->(?:in|de)crement(?:Quietly|Each)?\(",
            file.lexed.code[block.start : block.closing],
        )
        number = file.line_at(block.start + counter.start()) if counter else 0

        if number in file.added:
            yield number, "counter method on a model (add up in the Action, with one update())"


def is_simple(value: str) -> bool:
    if re.search(
        r"[\w\])]\s*\(|=>|\s\?\s|`|\b(?:if|for|new|await|yield|lambda|function|fn|async|match|throw)\b", value
    ):
        return False

    return not re.search(r"[()\[\]{}]|[,\\+*/%.|&=?:-]$", collapsed(value))


def statement_after(lines: list[str], use: str, *, is_fixed: bool) -> str:
    statement = ""

    for line in lines:
        statement += f"{line}\n" if statement or line.strip() else ""

        if statement and not re.search(r"[(\[{]", collapsed(statement)):
            if not is_fixed or re.search(use, statement):
                return statement

            statement = ""

    return ""


def single_use_locals(file: SourceFile) -> Iterator[Hit]:
    names = {".py": r"([a-z_]\w*)", ".php": r"(\$\w+)", SCRIPT_FILES: r"(?:const|let|var)\s+([\w$]+)"}
    defined = next((pattern for suffix, pattern in names.items() if file.path.endswith(suffix)), "(?!)()")
    fixed = r"(?i)(?<![a-z])[rbu]?(?:\"[^\"$]*\"|'[^']*')|\b(?:true|false|null|none|undefined)\b"
    repeated = r"\b(?:for|foreach|while|until|do|lambda|function|def|fn)\b" + ("" if ".php" in file.path else "|=>")

    for number, line in file.added_in(file.logic):
        indent, name, value = (re.findall(rf"^(\s*){defined}\s=\s([^=<\s].*?);?\s*$", line) or [("", "", "")])[0]
        body = next((block for block in reversed(functions_in(file)) if block.first < number <= block.last), None)

        if not name or not body or not is_simple(value) or numbers_to_name(file, value):
            continue

        use = rf"(?<![\w$.]){re.escape(name)}(?![\w$])"
        uses = [offset for offset in uses_of(file, re.escape(name)) if body.opening <= offset < body.closing]
        is_fixed = not re.search(r"[A-Za-z_$]", re.sub(fixed, "", file.lines[number - 1].partition("=")[2]))
        statement = statement_after(file.logic.split("\n")[number : body.last], use, is_fixed=is_fixed)
        before, *after = re.split(use, statement)
        is_changed = is_filled_later(file, re.escape(name), line) or (not is_fixed and re.search(r";|\{\n", before))
        is_beside = re.match(r"\s*", statement)[0] == indent and not re.search(repeated, statement)

        if len(uses) == len((line, *after)) == 2 and is_beside and not is_changed:
            yield number, f"variable {name} is used once ({INLINE})"
