import re
from collections.abc import Iterator
from itertools import accumulate, pairwise

from changes import try_git
from style_rules.blocks import Block
from style_rules.source import Hit, SourceFile


def opening_parenthesis(header: str) -> int:
    arrow = re.search(r"(\w+|\))\s*(?::[^=()]*)?=>$", header)

    if arrow:
        return matching_start(header, arrow.start(1)) if arrow[1] == ")" else -1

    keyword = list(re.finditer(r"\b(?:function|def|fn|func|fun)\b", header))
    after = (
        re.compile(r"(?:(?<=func)\s*\([^()]*\))?\s*&?[\w$]*\s*").match(header, keyword[-1].end()).end()
        if keyword
        else 0
    )
    angles = 0

    for at in range(after, len(header)):
        angles += (header[at] == "<") - (header[at] == ">" and header[at - 1] not in "-=")

        if header[at] == "(" and angles == 0:
            return at

    return -1


def matching_start(header: str, closing: int) -> int:
    depth = 0

    for at in range(closing, -1, -1):
        depth += (header[at] in ")]}") - (header[at] in "([{")

        if depth == 0:
            return at

    return -1


def parameters(header: str, opening: int) -> list[str]:
    tail = header[opening:]
    steps = ((part in "([{<") - (part in ")]}>" and tail[at - 1] not in "-=") for at, part in enumerate(tail))
    depths = list(accumulate(steps))
    closing = depths.index(0) if 0 in depths else 0
    cuts = [0, *(at for at in range(closing) if depths[at] == 1 and tail[at] == ","), closing]
    receivers = r"(?:&\s*)?(?:mut\s+)?(?:self|cls)(?:\s*:.*)?|this\s*:.*|[*/]|"

    return [
        tail[start + 1 : end]
        for start, end in pairwise(cuts)
        if not re.fullmatch(receivers, tail[start + 1 : end].strip())
    ]


def counts(file: SourceFile) -> list[tuple[str, Block, int, int]]:
    found = []
    most = 4
    most_for_constructor = 5

    for block in file.blocks:
        header = " ".join(file.logic[block.start : block.opening].split()).rstrip(" :{")
        opening = opening_parenthesis(header) if block.kind == "function" else -1
        is_constructor = re.search(r"\b(?:__construct|__init__|constructor)\s*\(", header)
        limit = most_for_constructor if is_constructor else most

        if opening >= 0:
            found.append((header[:opening], block, len(parameters(header, opening)), limit))

    return found


def many_parameters(file: SourceFile) -> Iterator[Hit]:
    now = [
        (key, block, count, limit)
        for key, block, count, limit in counts(file)
        if count > limit and file.has_added(block.first, file.line_at(block.opening - 1))
    ]
    before = try_git(file.repo, "show", f"{file.base}:{file.path}") if now else ""
    earlier = {key: count for key, _, count, _ in counts(SourceFile(file.repo, file.base, file.path, {}, before))}

    for key, block, count, limit in now:
        if count > earlier.get(key, 0):
            yield block.first, f"function with more than {limit} parameters (pass an object or split the function)"
