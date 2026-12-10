from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass
from typing import Any

from agent_hooks import event, shell
from agent_hooks.reported_once import ReportedOnce
from agent_hooks.state import JsonStore

MARKERS = (b'"run_in_background":true', b'"backgroundTaskId"', b"<task-notification>", b'"name":"TaskStop"', b'"name":"KillShell"', b'"agentId"', b'"resumedAgentId"')
NOTIFIED_TASK = re.compile(r"\A<task-notification>\s*<task-id>([\w-]+)</task-id>")
NOTIFIED_STATUS = re.compile(r"<status>(\w+)</status>")
STOPPING_TOOLS = {"TaskStop": "task_id", "KillShell": "shell_id"}
STOPPED_STATUSES = {"failed", "killed", "stopped"}
LSOF_TIMEOUT_SECONDS = 5
LABEL_LENGTH = 80
ACCOUNTED_FOR = re.compile(
    r"in the background|still running|keeps? (?:running|going)|\bwait(?:s|ing)? (?:on|for) (?!you\b|your\b)|\bwhen (?:it|they|both|that|this|those)\b[^.\n]*\bfinish",
    re.IGNORECASE,
)
SENTENCE_BREAK = re.compile(r"(?<=[.!?;])\s+|\n+")
MEANT_TO_KEEP_RUNNING = re.compile(r"(?:^|[\s/])watch-(?:prs|sessions)\.py\b|(?:^|[\s/])plannotator\b")


@dataclass(frozen=True)
class RunningTask:
    task: str
    label: str
    processes: list[str]
    ports: list[str]


@dataclass(frozen=True)
class Snapshot:
    tasks: dict[str, dict[str, str]]
    stopped: set[str]
    running: list[RunningTask]

    def owner(self, item: RunningTask) -> str:
        return self.tasks[item.task].get("agent", "")

    def is_paused(self, item: RunningTask) -> bool:
        return self.owner(item) not in {"", *self.stopped}


def subagents_directory(transcript: pathlib.Path) -> pathlib.Path:
    return transcript.with_suffix("") / "subagents"


def transcript_files(transcript: pathlib.Path) -> list[tuple[pathlib.Path, str]]:
    subagent_files = sorted(subagents_directory(transcript).glob("agent-*.jsonl"))

    return [(transcript, ""), *((path, path.stem.removeprefix("agent-")) for path in subagent_files)]


def new_lines(path: pathlib.Path, offset: int) -> tuple[list[bytes], int]:
    try:
        with open(path, "rb") as transcript:
            size = transcript.seek(0, os.SEEK_END)
            start = offset if offset <= size else 0
            transcript.seek(start)
            data = transcript.read()
    except OSError:
        return [], offset

    end = data.rfind(b"\n") + 1
    spans = set()

    for marker in MARKERS:
        position = data.find(marker, 0, end)

        while position >= 0:
            line_start = data.rfind(b"\n", 0, position) + 1
            line_end = data.find(b"\n", position, end)
            spans.add((line_start, line_end))
            position = data.find(marker, line_end, end)

    return [data[line_start:line_end] for line_start, line_end in sorted(spans)], start + end


def label(tool_input: dict[str, Any]) -> str:
    text = str(tool_input.get("description") or tool_input.get("command") or "").strip()
    first_line = text.splitlines()[0] if text else ""

    return first_line[:LABEL_LENGTH]


def programs(tool_input: dict[str, Any]) -> list[str]:
    return sorted({os.path.basename(command.program) for command in shell.commands(str(tool_input.get("command") or "")) if command.program})


def mark_ended(stored: dict[str, Any], task: str, stopped: bool) -> None:
    stored["ended"].append(task)

    if stopped and task not in stored["stopped"]:
        stored["stopped"].append(task)


def read_tool_uses(record: dict[str, Any], stored: dict[str, Any]) -> None:
    content = record.get("message", {}).get("content")

    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue

        name, tool_input = block.get("name"), block.get("input") or {}

        if name == "Bash" and tool_input.get("run_in_background"):
            stored["labels"][block.get("id", "")] = label(tool_input)
            stored.setdefault("programs", {})[block.get("id", "")] = programs(tool_input)
            stored.setdefault("kept", {})[block.get("id", "")] = bool(MEANT_TO_KEEP_RUNNING.search(str(tool_input.get("command") or "")))
        elif name in STOPPING_TOOLS:
            mark_ended(stored, str(tool_input.get(STOPPING_TOOLS[name], "")), stopped=True)


def read_launch(record: dict[str, Any], stored: dict[str, Any], agent: str) -> None:
    result = record.get("toolUseResult")

    if not isinstance(result, dict) or not result.get("backgroundTaskId") or not result.get("backgroundOutputPath"):
        return

    content = record.get("message", {}).get("content")
    tool_use_ids = [block.get("tool_use_id") for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    labels = [stored["labels"].pop(tool_use_id, "") for tool_use_id in tool_use_ids if tool_use_id]
    known_labels = [known_label for known_label in labels if known_label]
    launched_programs = [name for tool_use_id in tool_use_ids if tool_use_id for name in stored.setdefault("programs", {}).pop(tool_use_id, [])]
    kept = [stored.setdefault("kept", {}).pop(tool_use_id, False) for tool_use_id in tool_use_ids if tool_use_id]
    stored["started"][result["backgroundTaskId"]] = {
        "path": result["backgroundOutputPath"],
        "label": known_labels[0] if known_labels else "",
        "agent": agent,
        "programs": launched_programs,
        "keeps_running": any(kept),
    }


def read_notification(record: dict[str, Any], stored: dict[str, Any]) -> None:
    content = record.get("content") if record.get("type") == "queue-operation" else record.get("message", {}).get("content")
    notified = NOTIFIED_TASK.match(content) if isinstance(content, str) else None

    if notified:
        status = NOTIFIED_STATUS.search(content)
        mark_ended(stored, notified.group(1), stopped=bool(status) and status.group(1) in STOPPED_STATUSES)


def read_returned_agent(record: dict[str, Any], stored: dict[str, Any]) -> None:
    result = record.get("toolUseResult")

    if isinstance(result, dict) and result.get("agentId") and result.get("status") in {"completed", *STOPPED_STATUSES}:
        mark_ended(stored, str(result["agentId"]), stopped=result["status"] in STOPPED_STATUSES)


def read_resumed_agent(record: dict[str, Any], stored: dict[str, Any]) -> None:
    result = record.get("toolUseResult")
    agent = str(result.get("resumedAgentId") or "") if isinstance(result, dict) else ""

    if agent:
        stored["ended"] = [item for item in stored["ended"] if item != agent]
        stored["stopped"] = [item for item in stored["stopped"] if item != agent]
        stored.setdefault("resumed", []).append(agent)


def read_record(line: bytes, stored: dict[str, Any], agent: str) -> None:
    try:
        record = json.loads(line)
    except ValueError:
        return

    if not isinstance(record, dict):
        return

    read_tool_uses(record, stored)
    read_launch(record, stored, agent)
    read_notification(record, stored)
    read_returned_agent(record, stored)
    read_resumed_agent(record, stored)


def has_finished(transcript: pathlib.Path, agent: str, ended: set[str]) -> bool:
    if not agent or agent in ended:
        return True

    try:
        metadata = json.loads((subagents_directory(transcript) / ("agent-" + agent + ".meta.json")).read_text())
    except (OSError, ValueError):
        return False

    return isinstance(metadata, dict) and metadata.get("finished") is True


def open_tasks(hook_event: dict[str, Any]) -> tuple[dict[str, dict[str, str]], set[str]]:
    transcript = pathlib.Path(str(hook_event.get("transcript_path") or ""))

    if not transcript.is_file():
        return {}, set()

    def scan(stored: dict[str, Any]) -> tuple[dict[str, dict[str, str]], set[str]]:
        offsets = stored.setdefault("offsets", {})
        stored.setdefault("labels", {})
        stored.setdefault("started", {})
        stored.setdefault("stopped", [])
        ended = set(stored.get("ended", []))
        stored["ended"] = []

        for path, agent in transcript_files(transcript):
            lines, offsets[str(path)] = new_lines(path, offsets.get(str(path), 0))

            for line in lines:
                read_record(line, stored, agent)

        ended = (ended - set(stored.pop("resumed", []))) | set(stored["ended"])
        stored["started"] = {task: details for task, details in stored["started"].items() if task not in ended}
        stored["ended"] = sorted(ended)

        return dict(stored["started"]), set(stored["stopped"])

    return task_store(hook_event).update(scan)


def task_store(hook_event: dict[str, Any]) -> JsonStore:
    return JsonStore("verify-changes", event.session_name(hook_event) + "-background")


def forget(hook_event: dict[str, Any], finished_tasks: list[str]) -> None:
    def end(stored: dict[str, Any]) -> None:
        stored["ended"] = sorted({*stored.get("ended", []), *finished_tasks})
        stored["started"] = {task: details for task, details in stored.get("started", {}).items() if task not in finished_tasks}

    task_store(hook_event).update(end)


def lsof(*arguments: str) -> str:
    try:
        completed = subprocess.run(
            ["lsof", *arguments],
            capture_output=True,
            text=True,
            timeout=LSOF_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""

    return completed.stdout


def fields(output: str) -> list[tuple[str, str]]:
    return [(line[0], line[1:]) for line in output.splitlines() if line]


def holders(paths: list[str]) -> dict[str, dict[str, str]]:
    held: dict[str, dict[str, str]] = {}
    pid, command = "", ""
    output = lsof("-F", "pcn", "--", *paths)

    for field, value in fields(output):
        if field == "p":
            pid = value
        elif field == "c":
            command = value
        elif field == "n":
            held.setdefault(value, {})[pid] = command

    return held


def listening_ports(pids: list[str]) -> dict[str, list[str]]:
    ports: dict[str, list[str]] = {}
    pid = ""
    output = lsof("-a", "-p", ",".join(pids), "-iTCP", "-sTCP:LISTEN", "-P", "-n", "-F", "pn")

    for field, value in fields(output):
        if field == "p":
            pid = value
        elif field == "n":
            ports.setdefault(pid, []).append(value.rpartition(":")[2])

    return ports


def running_tasks(tasks: dict[str, dict[str, str]]) -> list[RunningTask]:
    paths = {os.path.realpath(details["path"]): task for task, details in tasks.items() if os.path.isfile(details["path"])}

    if not paths or not shutil.which("lsof"):
        return []

    held_paths = holders(sorted(paths))
    held = {paths[path]: processes for path, processes in held_paths.items() if path in paths}
    pids = sorted({pid for processes in held.values() for pid in processes})
    ports = listening_ports(pids) if held else {}

    return [
        RunningTask(
            task,
            tasks[task]["label"],
            [command + " " + pid for pid, command in sorted(processes.items())],
            sorted({port for pid in processes for port in ports.get(pid, [])}),
        )
        for task, processes in sorted(held.items())
    ]


def snapshot(hook_event: dict[str, Any]) -> Snapshot:
    tasks, stopped = open_tasks(hook_event)

    return Snapshot(tasks, stopped, running_tasks(tasks))


def paused_agents(current: Snapshot) -> set[str]:
    return {current.owner(item) for item in current.running if current.is_paused(item)}


def describe(running: RunningTask) -> str:
    listening = ", listening on " + ", ".join(running.ports) if running.ports else ""
    name = running.label + " (task " + running.task + ")" if running.label else "task " + running.task

    return "- " + name + ": " + ", ".join(running.processes) + listening


def sentences(message: str) -> list[str]:
    return [sentence for sentence in SENTENCE_BREAK.split(message.lower()) if sentence]


def shared_programs(current: Snapshot) -> set[str]:
    counts = Counter(program for item in current.running for program in set(current.tasks[item.task].get("programs", [])))

    return {program for program, count in counts.items() if count > 1}


def is_accounted_for(message: str, running: RunningTask, details: dict[str, Any], shared: set[str]) -> bool:
    names = [running.task, running.label, *(program for program in details.get("programs", []) if program not in shared)]
    named = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(name.lower()) for name in names if name) + r")(?![\w-])")

    return any(ACCOUNTED_FOR.search(sentence) and named.search(sentence) for sentence in sentences(message))


def report(hook_event: dict[str, Any], current: Snapshot) -> str:
    running_ids = {item.task for item in current.running}
    finished_tasks = [task for task in current.tasks if task not in running_ids]

    if finished_tasks:
        forget(hook_event, finished_tasks)

    message = str(hook_event.get("last_assistant_message") or "")
    shared = shared_programs(current)
    active = [
        item
        for item in current.running
        if not current.is_paused(item) and not current.tasks[item.task].get("keeps_running") and not is_accounted_for(message, item, current.tasks[item.task], shared)
    ]
    new_keys = set(ReportedOnce("verify-changes", event.session_name(hook_event)).keep_new(["background " + item.task for item in active]))
    found = [item for item in active if "background " + item.task in new_keys]

    if not found:
        return ""

    return (
        "These background commands you started are still running:\n"
        + "\n".join(describe(item) for item in found)
        + "\nStop each one before you finish, or say in one line why it keeps running."
    )
