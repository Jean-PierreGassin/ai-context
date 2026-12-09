from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

AFFIRMATIVES = {"yes", "yep", "yeah", "go", "release", "deploy", "ship", "approve", "approved"}
FILLERS = {"please", "ahead", "it", "now", "do", "ok", "okay", "sure", "to", "prod", "production", "thanks", "the", "and"}
HUMAN = "human"
QUEUED_COMMAND = "queued_command"
INTERRUPTED = "[Request interrupted by user"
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


def is_from_human(origin: Any) -> bool:
    return isinstance(origin, dict) and origin.get("kind") == HUMAN


def human_text(entry: dict[str, Any]) -> str | None:
    if entry.get("type") == "attachment":
        attachment = entry.get("attachment") or {}
        prompt = attachment.get("prompt")
        is_typed = attachment.get("type") == QUEUED_COMMAND and is_from_human(attachment.get("origin"))

        return prompt.strip() if is_typed and isinstance(prompt, str) else None

    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain") or entry.get("isCompactSummary"):
        return None

    blocks = content_blocks(entry)
    text = "\n".join(str(block.get("text", "")) for block in blocks if block.get("type") == "text").strip()

    if is_from_human(entry.get("origin")) or (text.startswith(INTERRUPTED) and all(block.get("type") == "text" for block in blocks)):
        return text

    return None


def assistant_text(entry: dict[str, Any]) -> str:
    if entry.get("type") != "assistant":
        return ""

    texts = [str(block.get("text", "")) for block in content_blocks(entry) if block.get("type") == "text"]

    return texts[-1] if texts else ""


def commands_after(transcript_path: str, approval: str, current_call: str) -> list[str]:
    entries = read_entries(transcript_path)
    positions = [index for index, entry in enumerate(entries) if entry.get("uuid") == approval]
    following = entries[positions[-1] + 1 :] if positions else []
    later = [block for entry in following for block in content_blocks(entry)]
    answered = {block.get("tool_use_id") for block in later if block.get("type") == "tool_result"}
    calls = [block for block in later if block.get("type") == "tool_use" and block.get("id") != current_call and block.get("id") in answered]
    inputs = [call.get("input") for call in calls]

    return [str(given["command"]) for given in inputs if isinstance(given, dict) and "command" in given]


def is_affirmative(text: str, named: frozenset[str] = frozenset()) -> bool:
    words = WORD.findall(text.lower())
    allowed = AFFIRMATIVES | FILLERS | named

    return "?" not in text and any(word in AFFIRMATIVES for word in words) and all(word in allowed for word in words)


def approval(transcript_path: str, asks: Callable[[str], bool], named: frozenset[str] = frozenset()) -> str:
    entries = read_entries(transcript_path)
    human = [index for index, entry in enumerate(entries) if human_text(entry) is not None]

    if not human:
        return ""

    answer = human[-1]
    previous = human[-2] if len(human) > 1 else -1
    replies = [text for text in map(assistant_text, entries[previous + 1 : answer]) if text]

    if not replies or not asks(replies[-1]) or not is_affirmative(human_text(entries[answer]) or "", named):
        return ""

    return str(entries[answer].get("uuid") or "")
