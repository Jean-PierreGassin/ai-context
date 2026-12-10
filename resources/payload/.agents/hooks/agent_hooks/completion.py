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


def unlinked_matches(rule: ResponseRule, text: str, labels: list[str]) -> list[str]:
    matches = [match.group(0) for match in rule.expression.finditer(text)]

    return list(dict.fromkeys(match for match in matches if not match or not any(match in label for label in labels)))


def broken_rule_summary(name: str, matches: list[str]) -> str:
    shown_matches = [match for match in matches if match]

    if not shown_matches:
        return name

    return name + " (" + ", ".join('"' + match + '"' for match in shown_matches) + ")"


def response_rules_report(message: str, rules: list[ResponseRule], has_edits: bool, linked_earlier: list[str]) -> str:
    readable_text = andon.prose(message)
    labels = [*linked_earlier, *linked_labels(message)]
    applicable_rules = [rule for rule in rules if has_edits or not rule.is_after_edits]
    rule_matches = [(rule.name, unlinked_matches(rule, readable_text, labels)) for rule in applicable_rules]
    broken_rules = [broken_rule_summary(name, matches) for name, matches in rule_matches if matches]

    if not broken_rules:
        return ""

    return (
        "Your last reply breaks these response rules: "
        + ", ".join(broken_rules)
        + ". Do not send the whole reply again: send only the sentences that fix them."
    )


EVIDENCE_QUESTIONS = (
    " Passing tests do not prove it works. If it reads or writes data, did you run it against real data"
    " (call its endpoint, run its command or query the database) and see the result? If it changes a page,"
    " did you run it from its worktree and take a screenshot as proof? Show that evidence in your reply"
    " (the screenshot's path, or the command and what it returned), or say plainly what you did not check and why."
)


def claims_report(claims: list[str], unverified_repositories: list[str], asks_for_evidence: bool = False) -> str:
    quoted_claims = ", ".join('"' + claim + '"' for claim in claims)
    changed = ", ".join(unverified_repositories)
    handoff = "Run " + HANDOFF_COMMAND + " from the repository root and show its output"

    if asks_for_evidence:
        return "Your reply says the work is finished (" + quoted_claims + "), but you changed " + changed + " after its handoff checks last passed." + EVIDENCE_QUESTIONS + " " + handoff + " too."

    return "Your reply says the work is finished (" + quoted_claims + "), but you changed " + changed + " after its handoff checks last passed. " + handoff + ", or say plainly what is still unverified."
