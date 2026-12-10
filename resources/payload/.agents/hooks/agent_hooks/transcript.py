from __future__ import annotations

import dataclasses
import functools
import json
import pathlib
import re
from dataclasses import dataclass
from typing import Any

from agent_hooks import background_tasks

MARKERS = (b'"tool_use"', b'"tool_result"', b'"type":"user"')
SYSTEM_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.DOTALL)
NOT_PROMPTS = ("<task-notification>", "<command-", "<local-command", "Stop hook feedback", "[Request interrupted")
Position = tuple[str, int, int, int]


@dataclass(frozen=True)
class ToolCall:
    position: Position
    agent: str
    identifier: str
    name: str
    tool_input: dict[str, Any]
    output: str = ""


@dataclass(frozen=True)
class Prompt:
    position: Position
    text: str


@dataclass
class Transcript:
    calls: list[ToolCall] = dataclasses.field(default_factory=list)
    prompts: list[Prompt] = dataclasses.field(default_factory=list)
    outputs: dict[str, str] = dataclasses.field(default_factory=dict)


def block_text(content: Any) -> str:
    if isinstance(content, str):
        return content

    blocks = content if isinstance(content, list) else []

    return "\n".join(str(block.get("text", "")) for block in blocks if isinstance(block, dict) and block.get("type") == "text")


def prompt_text(record: dict[str, Any]) -> str:
    content = record.get("message", {}).get("content")
    blocks = content if isinstance(content, list) else []

    if record.get("isMeta") or any(isinstance(block, dict) and block.get("type") == "tool_result" for block in blocks):
        return ""

    text = SYSTEM_REMINDER.sub("", block_text(content)).strip()

    return "" if text.startswith(NOT_PROMPTS) else text


def read_blocks(record: dict[str, Any], position: Position, agent: str, found: Transcript) -> None:
    content = record.get("message", {}).get("content")

    for index, block in enumerate(content if isinstance(content, list) else []):
        if not isinstance(block, dict):
            continue

        if block.get("type") == "tool_use":
            tool_input = block.get("input") if isinstance(block.get("input"), dict) else {}
            found.calls.append(ToolCall((*position[:-1], index), agent, str(block.get("id", "")), str(block.get("name", "")), tool_input))
        elif block.get("type") == "tool_result":
            found.outputs[str(block.get("tool_use_id", ""))] = block_text(block.get("content"))


def read_file(path: pathlib.Path, file_index: int, agent: str, found: Transcript) -> None:
    try:
        lines = path.read_bytes().splitlines()
    except OSError:
        return

    for line_index, line in enumerate(lines):
        if not any(marker in line for marker in MARKERS):
            continue

        try:
            record = json.loads(line)
        except ValueError:
            continue

        position = (str(record.get("timestamp") or ""), file_index, line_index, 0) if isinstance(record, dict) else None

        if position is None:
            continue

        read_blocks(record, position, agent, found)
        text = prompt_text(record) if not agent and record.get("type") == "user" else ""

        if text:
            found.prompts.append(Prompt(position, text))


@functools.cache
def read(transcript_path: str) -> Transcript:
    found = Transcript()
    transcript = pathlib.Path(transcript_path)

    if not transcript_path or not transcript.is_file():
        return found

    for file_index, (path, agent) in enumerate(background_tasks.transcript_files(transcript)):
        read_file(path, file_index, agent, found)

    found.calls = sorted((dataclasses.replace(call, output=found.outputs.get(call.identifier, "")) for call in found.calls), key=lambda call: call.position)
    found.prompts.sort(key=lambda prompt: prompt.position)

    return found
