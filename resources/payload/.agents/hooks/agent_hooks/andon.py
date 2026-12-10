from __future__ import annotations

import functools
import importlib
import re
from types import ModuleType

MAXIMUM_CLAIMS = 5
BLOCKQUOTE = re.compile(r"^ {0,3}>")
HANDOFF_TARGET = r"(?:for\s+(?:your\s+|you\s+to\s+)?(?:review|merge|production|release)|to\s+(?:merge|ship|deploy|release))\b"
READY_CLOSURE = re.compile(r"(?<!production[\s-])\bready\W*$", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"[.,!?;:\n]")
CONDITION = re.compile(r"\b(?:once|when|whenever|if|after|until|till|before|unless|as\s+soon\s+as)\b", re.IGNORECASE)
HANDOFF_CONTINUATION = re.compile(r"\s+" + HANDOFF_TARGET, re.IGNORECASE)
CONTRACTED_READY_CLAIM = re.compile(
    r"\b(?:it|this|that|everything)['’]s\s+(?:(?:all|now)\s+)?ready\s+" + HANDOFF_TARGET + r"(?=[^.!?\n]*(?:[.!\n]|$))",
    re.IGNORECASE,
)
CLAUSE_BOUNDARY = re.compile(r"[.!?;:\n]|\s[-–]\s|\*\*|\s(?:and|but|so|then)\s", re.IGNORECASE)
LINK_TARGET = re.compile(r"\]\([^)\s]*\)|https?://\S+")
LOWERCASE_READY = re.compile(r"\bready\b")
STATE_NAME = re.compile(r"\s[A-Z][a-z]+\W*$")
STATE_PLACE = re.compile(r"\s+(?:in|on)\s+(?:the\s+)?(?:[A-Z]\w*|tracker|board|dashboard|column)\b")
STATE_HOLDER = re.compile(r"\b(?:tickets?|issues?|cards?|status|columns?|board)\b", re.IGNORECASE)
ITEM_SUBJECT = re.compile(
    r"^\s*(?:(?:the|all|both|each|every|my|your|our|this|that|these|those|\d+)\s+)*(?:PRs?|pull requests?|merge requests?|review threads?|threads?)\b",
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


def clause_before(text: str, start: int) -> str:
    readable = LINK_TARGET.sub(lambda link: " " * len(link.group(0)), text[:start])
    boundaries = list(CLAUSE_BOUNDARY.finditer(readable))

    return readable[boundaries[-1].end() :] if boundaries else readable


def is_status_report(text: str, start: int, phrase: str) -> bool:
    clause = clause_before(text, start)
    names_a_place = bool(STATE_PLACE.match(text[start + len(phrase) :]) or STATE_HOLDER.search(clause))
    is_state_name = phrase[:1].islower() and bool(STATE_NAME.search(phrase)) and names_a_place
    is_item_status = bool(ITEM_SUBJECT.match(clause)) and not LOWERCASE_READY.search(phrase)

    return is_state_name or is_item_status


def completion_claims(message: str) -> list[str]:
    hook = claim_check_hook()
    text = hook._claim_reading(message)
    matches = [
        phrase
        for phrase, start, end in hook._iter_claim_matches(text)
        if not is_status_ready(phrase, text[end:]) and not is_conditional(text[:start]) and not is_status_report(text, start, phrase)
    ]
    readable_text = prose(text)
    contracted = CONTRACTED_READY_CLAIM.finditer(readable_text)
    matches += [match.group(0) for match in contracted if not is_status_report(readable_text, match.start(), match.group(0))]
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
