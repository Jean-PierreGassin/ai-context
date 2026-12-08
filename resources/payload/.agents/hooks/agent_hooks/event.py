from __future__ import annotations

import json
import sys
from typing import Any


def read_event() -> dict[str, Any]:
    return json.load(sys.stdin)


def file_safe(text: str) -> str:
    return "".join(character for character in text if character.isalnum() or character in "-_")


def session_name(event: dict[str, Any]) -> str:
    return file_safe(str(event.get("session_id", "default")))


def agent_name(event: dict[str, Any]) -> str:
    agent_id = file_safe(str(event.get("agent_id") or ""))

    return session_name(event) + ("-agent-" + agent_id if agent_id else "")


def decide(permission: str, reason: str) -> None:
    decision = {"hookEventName": "PreToolUse", "permissionDecision": permission, "permissionDecisionReason": reason}

    print(json.dumps({"hookSpecificOutput": decision}))


def deny(reason: str) -> None:
    decide("deny", reason)


def ask(reason: str) -> None:
    decide("ask", reason)


def update_input(tool_input: dict[str, Any], context: str) -> None:
    update = {"hookEventName": "PreToolUse", "updatedInput": tool_input, "additionalContext": context}

    print(json.dumps({"hookSpecificOutput": update}))


def block(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))


def add_context(event_name: str, context: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": context}}))


def notify(message: str) -> None:
    print(json.dumps({"systemMessage": message}))
