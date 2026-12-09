from __future__ import annotations

import functools
import importlib
import re
from types import ModuleType

MAXIMUM_CLAIMS = 5
BLOCKQUOTE = re.compile(r"^ {0,3}>")
HANDOFF_TARGET = r"(?:for\s+(?:review|merge|production|release)|to\s+(?:merge|ship|deploy|release))\b"
READY_CLOSURE = re.compile(r"(?<!production[\s-])\bready\W*$", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"[.,!?;:\n]")
CONDITION = re.compile(r"\b(?:once|when|whenever|if|after|until|till|before|unless|as\s+soon\s+as)\b", re.IGNORECASE)
HANDOFF_CONTINUATION = re.compile(r"\s+" + HANDOFF_TARGET, re.IGNORECASE)
CONTRACTED_READY_CLAIM = re.compile(
    r"\b(?:it|this|that|everything)['’]s\s+(?:(?:all|now)\s+)?ready\s+" + HANDOFF_TARGET + r"(?=[^.!?\n]*(?:[.!\n]|$))",
    re.IGNORECASE,
)


@functools.cache
def claim_check_hook() -> ModuleType:
    return importlib.import_module("agent_hooks.third_party.andon.claim_check_hook")


def is_status_ready(phrase: str, rest: str) -> bool:
    return bool(READY_CLOSURE.search(phrase)) and not HANDOFF_CONTINUATION.match(rest)


def is_conditional(before: str) -> bool:
    clause = SENTENCE_BREAK.split(before)[-1]

    return bool(CONDITION.search(clause))


def completion_claims(message: str) -> list[str]:
    hook = claim_check_hook()
    text = hook._claim_reading(message)
    matches = [
        phrase
        for phrase, start, end in hook._iter_claim_matches(text)
        if not is_status_ready(phrase, text[end:]) and not is_conditional(text[:start])
    ]
    matches += [match.group(0) for match in CONTRACTED_READY_CLAIM.finditer(prose(text))]
    claims: dict[str, str] = {}

    for match in matches:
        claims.setdefault(match.lower(), match)

    return list(claims.values())[:MAXIMUM_CLAIMS]


def markdown_code_spans(message: str) -> list[tuple[int, int]]:
    return list(claim_check_hook()._code_spans(message))


def prose(message: str) -> str:
    characters = list(message)

    for start, end in markdown_code_spans(message):
        characters[start:end] = " " * (end - start)

    unquoted_lines = [line for line in "".join(characters).splitlines() if not BLOCKQUOTE.match(line)]

    return "\n".join(unquoted_lines)
