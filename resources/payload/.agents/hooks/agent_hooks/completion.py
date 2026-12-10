from __future__ import annotations

import pathlib
import re
import shlex
from dataclasses import dataclass

from agent_hooks import andon, locations, patterns

HOOK_PATH = pathlib.Path(__file__).resolve().parents[1] / "verify-changes.sh"
HANDOFF_COMMAND = "sh " + shlex.quote(str(HOOK_PATH)) + " handoff"
AFTER_EDITS = "after-edits"
LINK_LABEL = re.compile(r"\[([^\]\n]+)\]\(")


@dataclass(frozen=True)
class ResponseRule:
    name: str
    expression: re.Pattern[str]
    is_after_edits: bool


def load_response_rules() -> list[ResponseRule]:
    lines = locations.config_lines("response-rules")
    rules = []

    for line in lines:
        is_after_edits = line.split(None, 1)[:1] == [AFTER_EDITS]
        parts = line.split(None, 2)[1:] if is_after_edits else line.split(None, 1)

        if len(parts) == 2 and patterns.is_valid_pattern(parts[1]):
            rules.append(ResponseRule(parts[0], re.compile(parts[1]), is_after_edits))

    return rules


def linked_labels(message: str) -> list[str]:
    return LINK_LABEL.findall(message)


def is_broken(rule: ResponseRule, text: str, labels: list[str]) -> bool:
    return any(not any(match.group(0) in label for label in labels) for match in rule.expression.finditer(text))


def response_rules_report(message: str, rules: list[ResponseRule], has_edits: bool, linked_earlier: list[str]) -> str:
    readable_text = andon.prose(message)
    labels = [*linked_earlier, *linked_labels(message)]
    applicable_rules = [rule for rule in rules if has_edits or not rule.is_after_edits]
    broken_rules = [rule.name for rule in applicable_rules if is_broken(rule, readable_text, labels)]

    if not broken_rules:
        return ""

    return "Your last reply breaks these response rules: " + ", ".join(broken_rules) + ". Send the reply again without them."


def claims_report(claims: list[str], unverified_repositories: list[str]) -> str:
    quoted_claims = ", ".join('"' + claim + '"' for claim in claims)

    return (
        "Your reply says the work is finished (" + quoted_claims + "), but you changed "
        + ", ".join(unverified_repositories)
        + " after its handoff checks last passed. Run "
        + HANDOFF_COMMAND
        + " from the repository root and show its output, or say plainly what is still unverified."
    )
