from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from agent_hooks import event, state

HOOK_NAME = "session-name"
REX_TIMEOUT_SECONDS = 3
PART_COUNTS = (2, 3)
JOB_ID_LENGTH = 8
SET_ARGUMENT_COUNT = 3
SEPARATOR = " - "
TICKET_KEY = re.compile(r"[A-Z][A-Z0-9]+-[0-9]+")
CAPITALISED = re.compile(r"[A-Z0-9]")
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)+")
FORMAT = "`<TICKET-KEY> - <Area> - <what it does>`, or `<Area> - <Kind> - <what it does>` without a ticket"
EXAMPLES = "`ABC-140 - Event resolution - adjusting the gate` or `Tooling - Agent setup - hardening foundations`"
RULES = "Area is the app or topic, never a repository path or a lowercase-hyphen slug."


def problem(name: str) -> str:
    parts = name.split(SEPARATOR)

    if not name.isprintable():
        return "it must be one line of plain text"

    if len(parts) not in PART_COUNTS:
        return "it needs two or three parts separated by ` - `"

    if any(not part or part != part.strip() for part in parts):
        return "a part is empty or has extra spaces"

    if any("/" in part or SLUG.fullmatch(part) for part in parts[:-1]):
        return "the area or kind is a path or a lowercase-hyphen slug"

    area = parts[1] if TICKET_KEY.fullmatch(parts[0]) else parts[0]

    if not CAPITALISED.match(area):
        return "the area must start with a capital letter"

    return ""


def tab_label(name: str) -> str:
    parts = name.split(SEPARATOR)
    area, *rest = parts[1:] if TICKET_KEY.fullmatch(parts[0]) else parts

    return SEPARATOR.join([area, rest[-1]]) if rest else area


def store(session_id: str) -> state.JsonStore:
    return state.JsonStore(HOOK_NAME, event.file_safe(session_id) or "default")


def claude_config_directory() -> pathlib.Path:
    return pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")


def job_state_path(session_id: str) -> pathlib.Path:
    return claude_config_directory() / "jobs" / event.file_safe(session_id)[:JOB_ID_LENGTH] / "state.json"


def load_job(session_id: str) -> dict[str, Any]:
    try:
        job = json.loads(job_state_path(session_id).read_text())
    except (OSError, ValueError):
        return {}

    return job if isinstance(job, dict) and job.get("sessionId") == session_id else {}


def rename_job(session_id: str, name: str) -> bool:
    job = load_job(session_id)

    if not job:
        return False

    path = job_state_path(session_id)
    job.update(name=name, nameSource="user")
    handle, temporary_path = tempfile.mkstemp(dir=path.parent, prefix=".session-name.")

    with os.fdopen(handle, "w") as output:
        json.dump(job, output, indent=2)

    os.chmod(temporary_path, path.stat().st_mode & 0o777)
    os.replace(temporary_path, path)

    return True


def run_rex(*arguments: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["rex", *arguments],
            capture_output=True,
            text=True,
            timeout=REX_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def rex_location() -> dict[str, Any]:
    completed = run_rex("whoami", "--json")

    try:
        location = json.loads(completed.stdout) if completed and completed.returncode == 0 else {}
    except ValueError:
        return {}

    return location if isinstance(location, dict) else {}


def renamed(*arguments: str) -> bool:
    completed = run_rex(*arguments)

    return bool(completed) and completed.returncode == 0


def rename_rex(name: str) -> str:
    if not os.environ.get("REX_BLOCK") or not shutil.which("rex"):
        return ""

    location = rex_location()
    session_id = str(location.get("session_id") or "")
    window_id = str(location.get("window_id") or "")

    if not session_id or not window_id:
        return " Rex could not find this terminal, so its labels are unchanged."

    renamed_session = renamed("session", "rename", session_id, name)
    renamed_tab = renamed("window", "rename", window_id, tab_label(name))

    if renamed_session and renamed_tab:
        return " Renamed the Rex session and tab."

    return " Rex did not take the new labels; carry on with the task."


def already_named(hook_event: dict[str, Any], session_id: str) -> bool:
    if load_job(session_id).get("nameSource") == "user":
        return True

    try:
        with open(str(hook_event.get("transcript_path") or ""), encoding="utf-8") as transcript:
            return any('"custom-title"' in line for line in transcript)
    except OSError:
        return False


def ask(session_id: str) -> str:
    command = "sh " + str(pathlib.Path(__file__).resolve().parents[1] / "session-name.sh") + " set " + session_id

    return (
        "Name this session once a request identifies the work (a greeting is not enough), before anything else that turn, "
        "and keep that name for the session. Format: " + FORMAT + ", such as " + EXAMPLES + ". " + RULES + " "
        "Set it by running `" + command + " '<name>'`; it sets the session title and, inside a terminal multiplexer "
        "it knows, the session and tab labels. Do not rename the session any other way."
    )


def on_prompt(hook_event: dict[str, Any]) -> None:
    session_id = str(hook_event.get("session_id") or "")

    if not session_id:
        return

    def decide(stored: dict[str, Any]) -> dict[str, Any]:
        name = stored.get("name")

        if name and stored.get("titled") != name:
            stored["titled"] = name
            return {"hookEventName": "UserPromptSubmit", "sessionTitle": name}

        if name or stored.get("asked") or already_named(hook_event, session_id):
            stored["asked"] = True
            return {}

        stored["asked"] = True
        return {"hookEventName": "UserPromptSubmit", "additionalContext": ask(session_id)}

    output = store(session_id).update(decide)

    if output:
        print(json.dumps({"hookSpecificOutput": output}))


def count_rejection(stored: dict[str, Any]) -> int:
    stored["rejections"] = stored.get("rejections", 0) + 1

    return stored["rejections"]


def set_name(session_id: str, name: str) -> int:
    found = problem(name)

    if found:
        rejections = store(session_id).update(count_rejection)

        if rejections > 1:
            print("Rejected " + json.dumps(name) + ": " + found + ". The session stays unnamed; carry on with the task.", file=sys.stderr)
        else:
            print("Rejected " + json.dumps(name) + ": " + found + ". Try once more in the format " + FORMAT + ", such as " + EXAMPLES + ". " + RULES, file=sys.stderr)

        return 1

    store(session_id).update(lambda stored: stored.update(name=name, asked=True))
    job_note = " Renamed the background session." if rename_job(session_id, name) else ""
    print("Named the session " + json.dumps(name) + ". The session title changes at the next prompt." + job_note + rename_rex(name))

    return 0


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["set"] and len(arguments) == SET_ARGUMENT_COUNT:
        return set_name(arguments[1], arguments[2])

    if arguments[:1] == ["prompt"]:
        on_prompt(event.read_event())
        return 0

    print("usage: session-name.sh prompt < event | session-name.sh set <session-id> '<name>'", file=sys.stderr)

    return 2
