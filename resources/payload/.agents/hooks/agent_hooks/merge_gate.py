from __future__ import annotations

import json
import os
import pathlib
import re
from typing import Any

from agent_hooks import event, locations, repository, shell

DENY_REASON = "Merging is the user's call. Ask them first."
ASK_REASON = "Merging is the user's call, and the latest request did not ask for this merge."
HEADLESS_ENTRYPOINTS = ("sdk-", "mcp")
MERGE_OPTIONS_WITH_VALUES = frozenset(
    {"-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email", "--match-head-commit"}
)
REPOSITORY_PATH = re.compile(r"(?:github\.com[:/])?(?P<owner>[\w.-]+)/(?P<name>[\w.-]+?)(?:\.git)?/?$")
PULL_REQUEST_URL = re.compile(r"github\.com/(?P<owner>[\w.-]+)/(?P<name>[\w.-]+)/pull/\d+")
MERGE_REQUEST = re.compile(
    r"\bmerge\b(?!\s+(?:the\s+)?(?:origin/|upstream/)?(?:main|master|trunk|develop)\b)"
    r"|\bkeep merging\b"
    r"|\b(?:ensure|make sure)\s+(?:it|they|this|that|everything|all)(?:['’]s|['’]re|\s+is|\s+are|\s+gets?)?\s+merged\b",
    re.IGNORECASE,
)
NEGATION = re.compile(r"\b(?:don['’]?t|do not|doesn['’]t|not|never|no|without|before|until|after|shouldn['’]t|won['’]t|can['’]t|cannot)\b[^.!?;\n]*$", re.IGNORECASE)
CLAUSE = re.compile(r"[^.!?,;\n]*(?:[.!?,;]+|\n|$)")
CLAUSE_OPENER = r"^\s*(?:(?:ok|okay|yes|yep|so|and|then|but|great|cool|sure|now|just)\s+)*"
POLITE_REQUEST = re.compile(CLAUSE_OPENER + r"(?:can|could|would|will)\s+you\b|\bplease\b", re.IGNORECASE)
QUESTION = re.compile(
    CLAUSE_OPENER + r"(?:what|why|how|when|where|who|which|whether"
    r"|do\s+(?:we|you|i|they)\b"
    r"|(?:should|shall|can|could|would|will|may|might|must|does|did|is|are|was|were|have|has)\s+(?:we|you|i|it|they|this|that|these|those)\b)",
    re.IGNORECASE,
)
INTERRUPTION = "[Request interrupted"
MERGE_SUBCOMMAND = ["pr", "merge"]
ARGUMENTS_START = 1 + len(MERGE_SUBCOMMAND)


def merge_commands(command: str, directory: str | None) -> list[shell.SimpleCommand]:
    return [simple for simple in shell.commands(command, directory) if simple.name == "gh" and simple.words[1:ARGUMENTS_START] == MERGE_SUBCOMMAND]


def repository_from_path(path: str) -> str:
    match = REPOSITORY_PATH.search(path.strip())

    return (match["owner"] + "/" + match["name"]).lower() if match else ""


def target_repository(command: shell.SimpleCommand) -> str:
    arguments = shell.parse_arguments(command.words[ARGUMENTS_START:], MERGE_OPTIONS_WITH_VALUES)
    named = arguments.value("-R", "--repo")

    if named:
        return repository_from_path(named)

    urls = [PULL_REQUEST_URL.search(operand) for operand in arguments.operands]
    url = next((match for match in urls if match), None)

    if url:
        return (url["owner"] + "/" + url["name"]).lower()

    directory = command.directory or ""

    return repository_from_path(repository.git(directory, "remote", "get-url", "origin")) if os.path.isdir(directory) else ""


def allowed_repositories() -> set[str]:
    config = locations.config_file("merge-allowed")
    lines = config.read_text().splitlines() if config.is_file() else []

    return {line.strip().lower() for line in lines if line.strip()}


def prompt_text(record: dict[str, Any]) -> str:
    if record.get("type") != "user" or record.get("isMeta") or record.get("toolUseResult") is not None:
        return ""

    content = record.get("message", {}).get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
    text = "\n".join(block.get("text", "") for block in blocks if isinstance(block, dict) and block.get("type") == "text").strip()

    return "" if text.startswith(("<", INTERRUPTION)) else text


def session_transcript(transcript: pathlib.Path) -> pathlib.Path:
    return transcript.parent.parent.with_suffix(".jsonl") if transcript.parent.name == "subagents" else transcript


def latest_prompt(transcript: pathlib.Path) -> str:
    try:
        lines = transcript.read_text(errors="replace").splitlines()
    except OSError:
        return ""

    for line in reversed(lines):
        try:
            text = prompt_text(json.loads(line))
        except ValueError:
            continue

        if text:
            return text

    return ""


def is_question(clause: str) -> bool:
    if POLITE_REQUEST.search(clause):
        return False

    return clause.rstrip().endswith("?") or bool(QUESTION.match(clause))


def instructs_merge(clause: str) -> bool:
    return not is_question(clause) and any(not NEGATION.search(clause[: request.start()]) for request in MERGE_REQUEST.finditer(clause))


def asks_to_merge(prompt: str) -> bool:
    return any(instructs_merge(clause.group()) for clause in CLAUSE.finditer(prompt))


def is_headless() -> bool:
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith(HEADLESS_ENTRYPOINTS)


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    command = hook_event.get("tool_input", {}).get("command", "")
    merges = merge_commands(command, hook_event.get("cwd") or None)

    if not merges:
        return 0

    allowed = allowed_repositories()

    if all(target_repository(merge) in allowed for merge in merges):
        event.decide("allow", "Merging is pre-approved for this repository.")
        return 0

    if asks_to_merge(latest_prompt(session_transcript(pathlib.Path(str(hook_event.get("transcript_path") or ""))))):
        event.decide("allow", "The user asked for this merge.")
        return 0

    if is_headless():
        event.deny(DENY_REASON)
        return 0

    event.ask(ASK_REASON)

    return 0
