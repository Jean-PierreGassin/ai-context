from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import accumulate

from style_rules.lexer import collapsed

FUNCTION = re.compile(
    r".*\b(?:function|fn|func|fun)\b|.*=>$|.*\)\s*(?:(?::|->)\s*[^{};=]+?)?\s*(?:throws\s+[\w.,\s]+)?$"
)
RUST_FUNCTION = re.compile(
    r".*\bfn\b|.*(?:^|[\s(,=])(?:move\s+)?\|[^|]*\|(?:\s*->\s*[^{};=]+?)?$|(?:.*\W)?async(?:\s+move)?$"
)
CLOSURE_LANGUAGE_FUNCTION = re.compile(r"(?!.*\b(?:class|struct|enum|protocol|extension|actor|interface|object)\b)")
CASE_LABEL = re.compile(r"\s*(?:(?:case\b[^:]*|default)\s*:(?!:)\s*)+")
ELSE = re.compile(r"else|elif|elsif")
EXIT = re.compile(r"(?:return|throw|raise|continue|break|exit|sys\.exit|die|panic!?|next(?!\())\b")

CONTINUES_PREVIOUS = r"\s*(?:\??->|\??\.|&&|\|\||[-+*/:?])"


@dataclass(eq=False)
class Block:
    header: str
    kind: str
    start: int
    opening: int
    first: int
    parent: Block | None
    closing: int = -1
    last: int = 0
    else_line: int = 0
    exits: bool = False

    @property
    def ancestors(self) -> list[Block]:
        return [self.parent, *self.parent.ancestors] if self.parent else []


def kind_of(header: str, function: re.Pattern[str]) -> str:
    word = re.match(
        r"(?:async\s+)?(?:(?P<continuation>else|elseif|elif|elsif|catch|except|finally|rescue|ensure)"
        r"|(?P<control>if|for|foreach|while|do|switch|match|try|loop|select|when|guard|unless|until)|(?P<container>class"
        r"|interface|trait|enum|struct|impl|namespace|object|module|type|extension|protocol|union))\b",
        header,
    )

    if word:
        return word.lastgroup

    if re.search(r"(?:=|=>|return|\()\s*(?:match|switch|when)\b", header):
        return "control"

    return "function" if function.match(header) else "other"


def every_branch_exits(block: Block, blocks: list[Block], last_statement: str) -> bool:
    if not EXIT.match(last_statement):
        return False

    if not ELSE.match(block.header):
        return bool(re.match(r"(?:if|unless)\b", block.header))

    return any(other.exits for other in blocks if other.else_line == block.first and other.closing <= block.start)


def header_in(text: str) -> str:
    lines = text.split("\n")
    statement = lines.pop()

    while lines:
        is_balanced = all(statement.count(left) >= statement.count(right) for left, right in ("()", "[]"))
        is_continued = re.match(CONTINUES_PREVIOUS, statement) or re.search(
            r"(?:[-=]>|[,(\[*/=.?|&]|(?<!\+)\+|(?<!-)-)$", lines[-1].rstrip()
        )

        if statement.strip() and is_balanced and not is_continued:
            break

        statement = f"{lines.pop()}\n{statement}"

    label = CASE_LABEL.match(statement)
    header = statement[label.end() :] if label else statement

    return header.lstrip()


def last_statement(body: str) -> str:
    return re.split(rf";|\n(?!{CONTINUES_PREVIOUS})", collapsed(body).rstrip("; \n\t"))[-1].strip()


def brace_blocks(code: str, function: re.Pattern[str] = FUNCTION) -> list[Block]:
    line_of = list(accumulate((character == "\n" for character in code), initial=1))
    blocks: list[Block] = []
    current = None
    boundary = 0

    for mark in re.finditer(r"[;{}]", code):
        position = mark.start()
        before, boundary = code[boundary:position], mark.end()

        if mark[0] == "{":
            raw_header = header_in(before)
            header, start = " ".join(raw_header.split()), position - len(raw_header)
            current = Block(header, kind_of(header, function), start, position, line_of[start], current)
            blocks.append(current)
        elif mark[0] == "}" and current:
            current.closing, current.last = position, line_of[position]

            if following := re.compile(r"\}\s*(?=else(?:if)?\b)").match(code, position):
                current.else_line = line_of[following.end()]
                statement = last_statement(code[current.opening + 1 : position])
                current.exits = every_branch_exits(current, blocks, statement)

            current = current.parent

    return [block for block in blocks if block.closing != -1]
