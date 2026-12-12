from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import takewhile
from typing import NamedTuple

from style_rules.blocks import ELSE, Block, every_branch_exits, kind_of

FUNCTION = re.compile(r"(?:async\s+)?(?:def|function)\b|[\w:.-]+\s*\(\)\s*\{")
BLOCK_END = re.compile(r"\}|(?:end|fi|done|esac)\b")


class Statement(NamedTuple):
    indent: int
    line: int
    offset: int
    text: str


def statements(code: str, is_python: bool) -> Iterator[Statement]:
    offset, depth, is_continued = 0, 0, False

    for number, line in enumerate(code.split("\n"), 1):
        text = line.strip()

        if text and not depth and not is_continued:
            expanded = line.expandtabs()
            yield Statement(len(expanded) - len(expanded.lstrip()), number, offset, text)

        opened = len(re.findall(r"[(\[{]", text)) - len(re.findall(r"[)\]}]", text))
        depth = max(0, depth + opened) if is_python else 0
        is_continued = text.endswith("\\")
        offset += len(line) + 1


def indented_blocks(code: str, is_python: bool) -> list[Block]:
    listed = [*statements(code, is_python), Statement(-1, 0, len(code), "")]
    blocks: list[Block] = []

    for index, (indent, line, offset, text) in enumerate(listed, 1):
        body = list(takewhile(lambda statement, indent=indent: statement.indent > indent, listed[index:]))

        if not body:
            continue

        parent = next((block for block in reversed(blocks) if block.closing > offset), None)
        block = Block(text, kind_of(text, FUNCTION), offset, body[0].offset, line, parent)
        following = listed[index + len(body)]
        block.closing = following.offset
        block.last = code[: following.offset].rstrip().count("\n") + 1

        if following.indent == indent and ELSE.match(following.text):
            block.else_line = following.line
        elif following.indent == indent and BLOCK_END.match(following.text):
            block.last = following.line

        outermost = min(statement.indent for statement in body)
        exits = [statement.text for statement in body if statement.indent == outermost]
        block.exits = every_branch_exits(block, blocks, exits[-1])
        blocks.append(block)

    return blocks
