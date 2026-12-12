from __future__ import annotations

import re
from collections.abc import Iterator

from style_rules.blocks import Block
from style_rules.patterns import MODEL
from style_rules.source import Hit, SourceFile

MAXIMUM_CONTROL_DEPTH = 3
MAXIMUM_FUNCTION_LINES = 50
MAXIMUM_RETURNS = 3

RETURN = re.compile(r"(?<![$>\w])return\b")
COUNTER = re.compile(r"\bfunction\s+(?:in|de)crement[A-Z]|\$this->(?:in|de)crement(?:Quietly|Each)?\(")


def functions_in(file: SourceFile) -> list[Block]:
    return [block for block in file.blocks if block.kind == "function"]


def deep_nesting(file: SourceFile) -> Iterator[Hit]:
    flagged = set()

    for block in file.blocks:
        levels = [outer for outer in (block, *block.ancestors) if outer.kind in ("control", "continuation")]
        is_too_deep = block.kind == "control" and len(levels) > MAXIMUM_CONTROL_DEPTH

        if is_too_deep and block.first in file.added and not flagged.intersection(levels):
            flagged.add(block)
            yield block.first, "nested over 3 control levels (return early or extract a function)"


def long_functions(file: SourceFile) -> Iterator[Hit]:
    for block in functions_in(file):
        length = block.last - block.first + 1
        added = sum(block.first <= number <= block.last for number in file.added)

        if added and length - added <= MAXIMUM_FUNCTION_LINES < length:
            yield block.first, "function over 50 lines (split it into named steps)"


def else_after_exit(file: SourceFile) -> Iterator[Hit]:
    for block in file.blocks:
        if block.exits and block.else_line in file.added:
            yield block.else_line, "else after an early exit (drop the else and dedent its body)"


def many_returns(file: SourceFile) -> Iterator[Hit]:
    functions = functions_in(file) if file.path.endswith(".php") else []
    returns = [found.start() for found in RETURN.finditer(file.lexed.code)]
    owners = [[block for block in functions if block.opening < start < block.closing][-1:] for start in returns]

    for block in functions:
        if owners.count([block]) > MAXIMUM_RETURNS and file.has_added(block.first, block.last):
            yield block.first, "function with more than 3 returns"


def logs_in_execute(file: SourceFile) -> Iterator[Hit]:
    functions = functions_in(file) if file.path.endswith("Action.php") else []
    executes = [block for block in functions if re.search(r"\bfunction execute\s*\(", block.header)]

    for number, line in file.added_in(file.lexed.code):
        if re.search(r"\bLog::", line) and any(block.first <= number <= block.last for block in executes):
            yield number, "Log call in execute (give it its own named method)"


def counters_on_models(file: SourceFile) -> Iterator[Hit]:
    for block in functions_in(file) if re.search(MODEL, file.lexed.code) else []:
        counter = COUNTER.search(file.lexed.code, block.start, block.closing)
        number = file.line_at(counter.start()) if counter else 0

        if number in file.added:
            yield number, "counter method on a model (add up in the Action, with one update())"
