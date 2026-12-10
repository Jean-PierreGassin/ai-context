from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from agent_hooks import event
from agent_hooks.reported_once import ReportedOnce

HOOK_NAME = "explain-tool-errors"


@dataclass(frozen=True)
class Signature:
    name: str
    error: re.Pattern[str]
    hint: str


SIGNATURES = (
    Signature(
        "gnu-stat-given-bsd-format",
        re.compile(r"^(?:\S*/)?stat: (?:cannot read file system information for '%|invalid option -- '%')", re.MULTILINE),
        "This `stat` is GNU stat, where -f reports the file system: use `stat -c` with GNU formats, such as `stat -c %y FILE` for the modification time or `stat -c %s FILE` for the size.",
    ),
    Signature(
        "gnu-cp-given-bsd-clone",
        re.compile(r"^(?:\S*/)?cp: invalid option -- 'c'", re.MULTILINE),
        "This `cp` is GNU cp, which has no -c: use `cp --reflink=auto` to clone where the file system allows it, or plain `cp`.",
    ),
)


def output_text(payload: dict[str, Any]) -> str:
    response = payload.get("tool_response")
    parts = [payload.get("error"), *(response.values() if isinstance(response, dict) else [response])]

    return "\n".join(part for part in parts if isinstance(part, str))


def main(arguments: list[str]) -> int:
    payload = event.read_event()
    text = output_text(payload)
    matched = [signature for signature in SIGNATURES if signature.error.search(text)]

    if not matched:
        return 0

    reported = ReportedOnce(HOOK_NAME, event.agent_name(payload))
    hints = [signature.hint for signature in matched if reported.is_first(signature.name)]

    if hints:
        event.add_context(payload.get("hook_event_name", "PostToolUseFailure"), " ".join(hints))

    return 0
