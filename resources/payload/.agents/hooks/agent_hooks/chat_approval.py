from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

AFFIRMATIVES = {"yes", "yep", "yeah", "go", "release", "deploy", "ship", "approve", "approved"}
FILLERS = {"please", "ahead", "it", "now", "do", "ok", "okay", "sure", "to", "prod", "production", "thanks", "the", "and"}
NOT_TYPED_PREFIXES = (
    "[system notification",
    "<task-notification",
    "<system-reminder",
    "<agent-message",
    "<teammate-message",
    "<local-command",
    "<command-",
    "<user-prompt-submit-hook",
    "[request interrupted",
    "stop hook feedback",
    "this session is being continued",
    "another claude session",
)
NOT_TYPED_MARKERS = ("hook blocking error", "hook feedback")
AGENT_TURN_PREFIXES = ("base directory for this skill",)
WORD = re.compile(r"[a-z0-9']+")


def read_entries(path: str) -> list[dict[str, Any]]:
    entries = []

    try:
        with open(path, encoding="utf-8", errors="replace") as transcript:
            for line in transcript:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue

                if isinstance(entry, dict):
                    entries.append(entry)
    except OSError:
        return []

    return entries


def content_blocks(entry: dict[str, Any]) -> list[dict[str, Any]]:
    content = (entry.get("message") or {}).get("content")

    if isinstance(content, str):
        return [{"type": "text", "text": content}]

    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def user_text(entry: dict[str, Any]) -> str | None:
    blocks = content_blocks(entry)

    if not blocks or any(block.get("type") != "text" for block in blocks):
        return None

    return "\n".join(str(block.get("text", "")) for block in blocks).strip()


def is_typed_by_user(entry: dict[str, Any]) -> bool:
    origin = entry.get("origin")

    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain"):
        return False

    if isinstance(origin, dict) and origin.get("kind") != "human":
        return False

    text = (user_text(entry) or "").lower()

    return bool(text) and not text.startswith(NOT_TYPED_PREFIXES) and not any(marker in text for marker in NOT_TYPED_MARKERS)


def is_agent_turn(entry: dict[str, Any]) -> bool:
    if entry.get("type") != "user":
        return True

    if any(block.get("type") == "tool_result" for block in content_blocks(entry)):
        return True

    return bool(entry.get("isMeta")) and (user_text(entry) or "").lower().startswith(AGENT_TURN_PREFIXES)


def last_reply(entries: list[dict[str, Any]]) -> str:
    for entry in reversed(entries):
        if is_typed_by_user(entry):
            return ""

        texts = [str(block.get("text", "")) for block in content_blocks(entry) if block.get("type") == "text"]

        if entry.get("type") == "assistant" and texts:
            return texts[-1]

    return ""


def is_affirmative(text: str, named: frozenset[str] = frozenset()) -> bool:
    words = WORD.findall(text.lower())
    allowed = AFFIRMATIVES | FILLERS | named

    return "?" not in text and any(word in AFFIRMATIVES for word in words) and all(word in allowed for word in words)


def approved(transcript_path: str, asks_about: Callable[[str], bool], named: frozenset[str] = frozenset()) -> bool:
    entries = read_entries(transcript_path)
    typed = [index for index, entry in enumerate(entries) if is_typed_by_user(entry)]

    if not typed:
        return False

    answer_index = typed[-1]

    if not all(is_agent_turn(entry) for entry in entries[answer_index + 1 :]):
        return False

    return asks_about(last_reply(entries[:answer_index])) and is_affirmative(user_text(entries[answer_index]) or "", named)
