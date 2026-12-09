from __future__ import annotations

import json
import os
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


def command(event: dict[str, Any]) -> str:
    return str((event.get("tool_input") or {}).get("command") or "")


def working_directory(event: dict[str, Any]) -> str:
    return str(event.get("cwd") or os.getcwd())


def is_headless() -> bool:
    entrypoint = os.environ.get("CLAUDE_CODE_ENTRYPOINT", "cli")

    return entrypoint.startswith("sdk-") or entrypoint == "mcp"


JOINED_FIELDS = {"reason", "systemMessage"}
pending_output: dict[str, Any] = {}


def respond(fields: dict[str, Any]) -> None:
    for name, value in fields.items():
        is_joined = name in JOINED_FIELDS and name in pending_output
        pending_output[name] = pending_output[name] + "\n\n" + value if is_joined else value


def flush() -> None:
    if pending_output:
        print(json.dumps(pending_output))
        pending_output.clear()


def decide(permission: str, reason: str) -> None:
    decision = {"hookEventName": "PreToolUse", "permissionDecision": permission, "permissionDecisionReason": reason}

    respond({"hookSpecificOutput": decision})


def deny(reason: str) -> None:
    decide("deny", reason)


def block(reason: str) -> None:
    respond({"decision": "block", "reason": reason})


def add_context(event_name: str, context: str) -> None:
    respond({"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": context}})


def notify(message: str) -> None:
    respond({"systemMessage": message})
