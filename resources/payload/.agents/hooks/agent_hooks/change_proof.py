from __future__ import annotations

import functools
import json
import os
import re
from collections.abc import Iterator
from typing import Any

from agent_hooks import event, evidence, proof, repository, shell
from agent_hooks.branch_changes import changed_since, merge_base
from agent_hooks.transcript import ToolCall


@functools.cache
def changed_paths(root: str) -> frozenset[str]:
    found_patterns = evidence.load_patterns()
    files = changed_since(root, merge_base(root))

    return frozenset(file for file in files if evidence.file_kind(file, found_patterns) == "behaviour")


def reviewed_commit(output: str) -> str:
    report_start = output.find('{\n  "could_not_run"')

    if report_start < 0:
        return ""

    try:
        report, _ = json.JSONDecoder().raw_decode(output[report_start:])
    except ValueError:
        return ""

    has_open_findings = any(report.get(group) for group in ("findings", "unverified", "unattributed"))

    return "" if has_open_findings or "findings" not in report else str(report.get("head_commit") or "")


def roots_of(command: shell.SimpleCommand) -> set[str]:
    folders = [command.directory, *(os.path.dirname(word) for word in (command.program, *command.words) if os.path.isabs(word) and os.path.isfile(word))]

    return {root for folder in folders if folder and os.path.isdir(folder) for root in [repository.toplevel(folder)] if root}


def is_local(address: str) -> bool:
    local_address = re.compile(r"\b(?:localhost|127\.0\.0\.1|0\.0\.0\.0|[\w-]+\.(?:test|local|localhost))(?![\w.-])|\[::1\]")

    return bool(local_address.search(address))


def asks_elsewhere(words: list[str], found_patterns: evidence.Patterns) -> bool:
    http_clients = {"curl", "wget", "xh", "http", "https"}
    request = " ".join(words)

    return os.path.basename(words[0]) in http_clients and not is_local(request) and not found_patterns.data_commands.search(request)


def roots_run(command: str, directory: str) -> Iterator[str]:
    found_patterns = evidence.load_patterns()

    for simple in shell.nested_commands(command, directory):
        words = evidence.unwrapped(simple.words)

        if not words or os.path.basename(words[0]) in evidence.NOT_PRODUCING or asks_elsewhere(words, found_patterns):
            continue

        yield from (root for root in roots_of(simple) if evidence.is_runtime_command(words, found_patterns, set(changed_paths(root))))


def shows_the_change(call: ToolCall, root: str) -> bool:
    path = str(call.tool_input.get("file_path") or "")

    if call.name != "Read":
        return evidence.is_visual_tool(call, evidence.load_patterns())

    if not evidence.IMAGE.search(path) or not os.path.isfile(path) or repository.git(os.path.dirname(path), "ls-files", "--", os.path.basename(path)):
        return False

    committed_at = float(repository.git(root, "log", "-1", "--format=%ct") or 0)

    return os.path.getmtime(path) >= committed_at


def proven(hook_event: dict[str, Any]) -> Iterator[tuple[str, str]]:
    reviewer = "code-reviewer"
    directory = event.working_directory(hook_event)
    command = event.command(hook_event)

    if hook_event.get("tool_name") == "Bash":
        response = hook_event.get("tool_response")

        if not isinstance(response, dict) or response.get("interrupted") or response.get("backgroundTaskId"):
            return

        output = str(response.get("stdout") or "")
        yield from ((proof.committed_head(root), proof.RUNTIME) for root in set(roots_run(command, directory)))

        if hook_event.get("agent_type") == reviewer and "attribute-findings.py" in command:
            yield reviewed_commit(output), proof.REVIEW

        return

    call = ToolCall(("", 0, 0, 0), "", str(hook_event.get("tool_name") or ""), hook_event.get("tool_input") or {})
    root = repository.toplevel(directory) if os.path.isdir(directory) else ""

    if root and shows_the_change(call, root):
        yield proof.committed_head(root), proof.VISUAL

    address = str(call.tool_input.get("url") or "")
    found_patterns = evidence.load_patterns()
    is_elsewhere = bool(address) and asks_elsewhere(["curl", address], found_patterns)

    if root and found_patterns.data_tools.search(call.name) and not is_elsewhere:
        yield proof.committed_head(root), proof.RUNTIME


def main(arguments: list[str]) -> int:
    for commit, kind in proven(event.read_event()):
        proof.record(commit, kind)

    return 0
