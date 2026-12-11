from __future__ import annotations

import contextlib
import ctypes
import enum
import fcntl
import fnmatch
import json
import os
import pathlib
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import urllib.parse
from collections.abc import Iterator
from typing import Any

from agent_hooks import event, locations, repository, state


class PlacedBy(enum.StrEnum):
    NAME = "name"
    FOLDER = "folder"


HOOK_NAME = "session-name"
TAB_LOCK_NAME = "agent-tab"
ALREADY_IN_AREA = "already in the area session"
LABELLED_IN_PLACE = "labelled its own session"
GATHERED = "gathered the area session's tabs"
GATHER_LEFT_OPEN = "left the area session open"
REX_TIMEOUT_SECONDS = 3
UNIX_SERVER = "unix://"
PART_COUNT = 3
ASK_LIMIT = 3
TITLE_ATTEMPTS = 2
REJECTION_LIMIT = 2
JOB_ID_LENGTH = 8
SET_ARGUMENT_COUNT = 3
USAGE_STATUS = 2
SEPARATOR = " - "
NAME_ASSIGNMENT = "--name="
ORCHESTRATOR = "Orchestrator"
KERN_PROCARGS2 = (1, 49)
ARGUMENT_COUNT_BYTES = 4
TICKET_KEY = re.compile(r"[A-Z][A-Z0-9]+-[0-9]+")
CAPITAL = re.compile(r"[A-Z]")
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)+")
WORD_START = re.compile(r"(^|[-_ ])([a-z])")
KINDS = ("Bug fix", "Feature", "Refactor", "Chore", "Docs", "Review", "Investigation", "Spike")
KIND_LIST = ", ".join(KINDS[:-1]) + " or " + KINDS[-1]
EXAMPLE = "ABC-140 - Report export - adjusting the gate"
FORMAT = "`<TICKET-KEY> - <Area> - <what it does>`, or `<Area> - <Kind> - <what it does>` without a ticket"
EXAMPLES = "`" + EXAMPLE + "` or `Billing - Bug fix - invoice rounding`"
RULES = (
    "Area starts with a capital letter and is the app or topic. Kind is the type of work, one of " + KIND_LIST + ", written exactly so: "
    "Feature adds behaviour people use, Chore changes settings, limits, data or tooling without new behaviour, "
    "Review checks someone's change, Investigation finds out what happened, Spike tries out how something could be built. "
    "Neither is a path or a lowercase-hyphen slug."
)


def problem(name: str) -> str:
    parts = name.split(SEPARATOR)

    if not name.isprintable():
        return "it must be one line of plain text"

    if len(parts) != PART_COUNT:
        return "it needs three parts separated by ` - `"

    if any(not part or part != part.strip() for part in parts):
        return "a part is empty or has extra spaces"

    if any("/" in part or SLUG.fullmatch(part) for part in parts[:-1]):
        return "the area or kind is a path or a lowercase-hyphen slug"

    if not CAPITAL.match(name_area(name)):
        return "the area must start with a capital letter"

    return "" if TICKET_KEY.fullmatch(parts[0]) or parts[1] in KINDS else "the kind must be one of " + KIND_LIST


def name_area(name: str) -> str:
    parts = name.split(SEPARATOR)

    return parts[1] if TICKET_KEY.fullmatch(parts[0]) else parts[0]


def tab_label(name: str) -> str:
    parts = name.split(SEPARATOR)
    kind = parts[0] if TICKET_KEY.fullmatch(parts[0]) else parts[1]

    return kind + SEPARATOR + parts[-1]


def main_checkout(directory: str) -> str:
    common = repository.git(directory, "rev-parse", "--path-format=absolute", "--git-common-dir") if os.path.isdir(directory) else ""

    if not common:
        return ""

    path = pathlib.Path(common)

    return str(path.parent) if path.name == ".git" else repository.toplevel(directory)


def described_areas() -> list[tuple[str, list[str], str]]:
    lines = locations.config_lines(HOOK_NAME)
    areas = []

    for line in lines:
        area, _, rest = line.partition(":")
        globs, _, description = rest.partition("#")

        if area.strip() and not area.lstrip().startswith("#"):
            areas.append((area.strip(), [os.path.expanduser(glob) for glob in globs.split()], description.strip()))

    return areas


def listed_areas() -> list[tuple[str, list[str]]]:
    return [(area, globs) for area, globs, _ in described_areas()]


def matching_area(folder: str) -> str:
    for area, globs in listed_areas():
        if any(fnmatch.fnmatch(folder, glob) or fnmatch.fnmatch(folder, os.path.realpath(glob)) for glob in globs):
            return area

    return ""


def area_for(directory: str) -> str:
    checkout = main_checkout(directory)

    if checkout:
        return matching_area(checkout) or WORD_START.sub(lambda match: match.group(1) + match.group(2).upper(), os.path.basename(checkout))

    if not directory or not os.path.isdir(directory):
        return ""

    folder = pathlib.Path(os.path.realpath(directory))

    for enclosing in (folder, *folder.parents):
        area = matching_area(str(enclosing))

        if area:
            return area

    return ""


def is_area_label(label: Any, area: str) -> bool:
    return isinstance(label, str) and label.casefold() == area.casefold()


def listed_area(area: str) -> str:
    return next((listed for listed, _ in listed_areas() if is_area_label(listed, area)), "")


def stored_area(stored: dict[str, Any], directory: str) -> str:
    if "area" not in stored:
        stored["area"] = area_for(directory)

    return str(stored["area"])


def store(session_id: str) -> state.JsonStore:
    return state.JsonStore(HOOK_NAME, event.file_safe(session_id))


def custom_titles(transcript_path: str) -> list[str]:
    titles: list[str] = []

    try:
        with open(transcript_path, encoding="utf-8") as transcript:
            lines = [line for line in transcript if '"custom-title"' in line]
    except OSError:
        return titles

    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue

        if isinstance(record, dict) and record.get("type") == "custom-title":
            titles.append(str(record.get("customTitle") or ""))

    return titles


def claude_config() -> pathlib.Path:
    return pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")


def job_state_path(session_id: str) -> pathlib.Path:
    return claude_config() / "jobs" / event.file_safe(session_id)[:JOB_ID_LENGTH] / "state.json"


def session_record(path: pathlib.Path, session_id: str) -> dict[str, Any]:
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}

    return record if isinstance(record, dict) and record.get("sessionId") == session_id else {}


def load_job(session_id: str) -> dict[str, Any]:
    return session_record(job_state_path(session_id), session_id)


def named_by_hook(session_id: str) -> bool:
    running = claude_config() / "sessions" / (str(owner_pid()) + ".json")

    return session_record(running, session_id).get("nameSource") == "hook"


def named_by_user(session_id: str, transcript_path: str) -> bool:
    return load_job(session_id).get("nameSource") == "user" or bool(custom_titles(transcript_path)) or bool(launch_name())


def process_arguments(pid: int) -> list[str]:
    command_line = pathlib.Path("/proc") / str(pid) / "cmdline"

    if command_line.is_file():
        return command_line.read_bytes().decode(errors="replace").split("\0")[:-1]

    try:
        sysctl = ctypes.CDLL(None).sysctl
        query = (ctypes.c_int * len(KERN_PROCARGS2 + (pid,)))(*KERN_PROCARGS2, pid)
        size = ctypes.c_size_t(0)
        found = sysctl(query, len(query), None, ctypes.byref(size), None, 0) == 0
        buffer = ctypes.create_string_buffer(size.value)
        found = found and sysctl(query, len(query), buffer, ctypes.byref(size), None, 0) == 0
    except (OSError, AttributeError):
        return []

    if not found:
        return []

    count = int.from_bytes(buffer.raw[:ARGUMENT_COUNT_BYTES], sys.byteorder)
    _, _, after_executable = buffer.raw[ARGUMENT_COUNT_BYTES:size.value].partition(b"\0")
    words = after_executable.lstrip(b"\0").split(b"\0")

    return [word.decode(errors="replace") for word in words[:count]]


def launch_name() -> str:
    name_options = ("-n", "--name")
    arguments = process_arguments(owner_pid())

    for index, argument in enumerate(arguments[1:], start=1):
        if argument in name_options and index + 1 < len(arguments):
            return arguments[index + 1].strip()

        if argument.startswith(NAME_ASSIGNMENT):
            return argument.removeprefix(NAME_ASSIGNMENT).strip()

    return ""


def label_tab(session_id: str, name: str) -> None:
    if not name or not os.environ.get("REX_BLOCK") or not shutil.which("rex") or not terminal_owner(session_id):
        return

    location = rex_location()
    rex_window = str(location.get("window_id") or "")

    if rex_window:
        run_rex("window", "rename", rex_window, name)

    if name == ORCHESTRATOR and may_label_session(location, name):
        run_rex("session", "rename", str(location["session_id"]), name)


def is_orchestrator(stored: dict[str, Any]) -> bool:
    return bool(stored.get("orchestrator")) or launch_name() == ORCHESTRATOR


def become_orchestrator(stored: dict[str, Any], session_id: str) -> None:
    titles = custom_titles(stored["transcript"])
    is_hook_title = named_by_hook(session_id) or (bool(titles) and titles[-1] == stored.get("name"))
    stored["orchestrator"] = True

    if stored.get("name") == ORCHESTRATOR or (named_by_user(session_id, stored["transcript"]) and not is_hook_title):
        return

    stored["name"] = ORCHESTRATOR
    stored.pop("title_settled", None)
    stored.pop("title_attempts", None)


def ask(session_id: str, area: str) -> str:
    script = str(pathlib.Path(__file__).resolve().parents[1] / "session-name.sh")
    command = " ".join(shlex.quote(word) for word in ("sh", script, "set", session_id, EXAMPLE))
    listed_names = ", ".join("`" + listed + "`" + (" (" + description + ")" if description else "") for listed, _, description in described_areas())
    listed_hint = " Outside a repository, pick the area of the repository the work will change, whatever channel, product or service the request names: " + listed_names + "." if listed_names else ""
    area_hint = " The area for this folder is `" + area + "`." if area else listed_hint

    return (
        "Name this session once a request identifies the work (a greeting is not enough), before anything else that turn. "
        "It is named once and keeps that name. Format: " + FORMAT + ", such as " + EXAMPLES + ". " + RULES + area_hint + " "
        "It sets the session title and, inside a terminal multiplexer it knows, the tab label `<Kind> - <what it does>` "
        "and, for a session that still has the label Rex generated, the session label to the area, "
        "or joins the tab with the session that already carries the area. "
        "Do not rename the session or tab any other way. Run, with your name in place of the example, quoted for the shell: `" + command + "`"
    )


def is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

    return True


def owner_pid() -> int:
    return int(os.environ.get("CLAUDE_PID") or os.getppid())


def claim_terminal(session_id: str) -> None:
    block = os.environ.get("REX_BLOCK", "")

    if not block or os.environ.get("CLAUDE_CODE_ENTRYPOINT", "cli") != "cli":
        return

    pid = owner_pid()

    def claim(claims: dict[str, Any]) -> None:
        owner = claims.get(block) or {}
        is_other_live_owner = owner.get("session") != session_id and owner.get("pid") != pid and is_alive(int(owner.get("pid") or 0))

        if not owner or not is_other_live_owner:
            claims[block] = {"session": session_id, "pid": pid}

    state.JsonStore(HOOK_NAME, "terminals").update(claim)


def terminal_owner(session_id: str) -> dict[str, Any]:
    owner = state.JsonStore(HOOK_NAME, "terminals").load().get(os.environ.get("REX_BLOCK", "")) or {}

    return owner if owner.get("session") == session_id else {}


def rex_session_view(location: dict[str, Any]) -> dict[str, Any]:
    rex_session = str(location.get("session_id") or "")

    return rex_json("session", "inspect", rex_session, "--json") if rex_session else {}


def is_unnamed(stored: dict[str, Any], session_id: str, transcript_path: str) -> bool:
    if stored.get("name") or stored.get("rejections", 0) >= REJECTION_LIMIT:
        return False

    return not named_by_user(session_id, transcript_path)


def on_start(hook_event: dict[str, Any]) -> None:
    session_id = str(hook_event.get("session_id") or "")

    if event.is_headless() or not session_id:
        return

    claim_terminal(session_id)

    if hook_event.get("source") != "compact":
        label_tab(session_id, launch_name())

    transcript_path = str(hook_event.get("transcript_path") or "")
    directory = event.working_directory(hook_event)

    def remember(stored: dict[str, Any]) -> dict[str, Any]:
        if hook_event.get("source") != "compact":
            stored.pop("placed_area", None)
            stored.pop("placed_by", None)
            stored["start_area"] = area_for(directory)

        stored.update(transcript=transcript_path, area=stored.get("placed_area") or area_for(directory))
        return dict(stored)

    stored = store(session_id).update(remember)

    if hook_event.get("source") == "compact" and is_unnamed(stored, session_id, transcript_path):
        event.add_context("SessionStart", ask(session_id, stored["area"]))


def title_output(stored: dict[str, Any]) -> dict[str, Any]:
    name = stored["name"]

    if stored.get("title_settled"):
        return {}

    if stored.get("title_attempts", 0) and name in custom_titles(stored.get("transcript", "")):
        stored["title_settled"] = "confirmed"
        return {}

    if stored.get("title_attempts", 0) < TITLE_ATTEMPTS:
        stored["title_attempts"] = stored.get("title_attempts", 0) + 1
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "sessionTitle": name}}

    stored["title_settled"] = "unconfirmed"

    return {"systemMessage": "The session title did not change to " + json.dumps(name) + "; set it with /rename " + name}


def on_prompt(hook_event: dict[str, Any]) -> None:
    session_id = str(hook_event.get("session_id") or "")

    if event.is_headless() or not session_id:
        return

    orchestrate_command = re.compile(r"/orchestrate(\s|$)")
    starts_orchestrator = bool(orchestrate_command.match(str(hook_event.get("prompt") or "")))

    if starts_orchestrator:
        label_tab(session_id, ORCHESTRATOR)

    def decide(stored: dict[str, Any]) -> dict[str, Any]:
        stored["transcript"] = str(hook_event.get("transcript_path") or stored.get("transcript") or "")

        if starts_orchestrator:
            become_orchestrator(stored, session_id)

        if stored.get("name"):
            return title_output(stored)

        if stored.get("asks", 0) >= ASK_LIMIT or not is_unnamed(stored, session_id, stored["transcript"]):
            return {}

        stored["asks"] = stored.get("asks", 0) + 1
        area = stored_area(stored, event.working_directory(hook_event))

        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ask(session_id, area)}}

    event.respond(store(session_id).update(decide))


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


def rex_json(*arguments: str) -> dict[str, Any]:
    completed = run_rex(*arguments)

    try:
        parsed = json.loads(completed.stdout) if completed and completed.returncode == 0 else {}
    except ValueError:
        return {}

    return parsed if isinstance(parsed, dict) else {}


def rex_location() -> dict[str, Any]:
    return rex_json("whoami", "--json")


def renamed(*arguments: str) -> bool:
    completed = run_rex(*arguments)

    return bool(completed) and completed.returncode == 0


def rename_rex(session_id: str, name: str) -> str:
    if not os.environ.get("REX_BLOCK") or not shutil.which("rex"):
        return ""

    owner = terminal_owner(session_id)

    if not owner:
        return " Rex labels are unchanged: this terminal belongs to another session."

    location = rex_location()
    rex_session = str(location.get("session_id") or "")
    rex_window = str(location.get("window_id") or "")

    if not rex_session or not rex_window:
        return " Rex could not find this terminal, so its labels are unchanged."

    renamed_tab = renamed("window", "rename", rex_window, tab_label(name))
    area = store(session_id).update(lambda stored: stored_area(stored, os.getcwd()))
    named_area = "" if area else listed_area(name_area(name))
    named_reply = named_area_reply(session_id, named_area, renamed_tab) if named_area else ""

    return named_reply or area_label_reply(location, area, renamed_tab)


def named_area_reply(session_id: str, area: str, renamed_tab: bool) -> str:
    outcome = placed(session_id, area, PlacedBy.NAME)

    if outcome == ALREADY_IN_AREA:
        tab = " Renamed the Rex tab" if renamed_tab else " Rex refused the tab label"

        return tab + "; it is already in the " + json.dumps(area) + " session."

    return placed_reply(area, renamed_tab, outcome) if outcome else ""


def placed_reply(area: str, renamed_tab: bool, outcome: str) -> str:
    tab = " Renamed the Rex tab and" if renamed_tab else " Rex refused the tab label, but"
    replies = {
        LABELLED_IN_PLACE: tab + " labelled its session " + json.dumps(area) + ".",
        GATHERED: tab + " brought the " + json.dumps(area) + " session's tabs into this one, now labelled " + json.dumps(area) + ".",
        GATHER_LEFT_OPEN: tab + " brought tabs from the " + json.dumps(area) + " session into this one and left the " + json.dumps(area) + " session open.",
    }

    return replies.get(outcome) or moved_reply(area, renamed_tab, outcome)


def moved_reply(area: str, renamed_tab: bool, closed: str) -> str:
    moved = " Renamed the Rex tab and moved it" if renamed_tab else " Rex refused the tab label, but the tab moved"

    return moved + " into the " + json.dumps(area) + " session and " + closed + "."


def area_label_reply(location: dict[str, Any], area: str, renamed_tab: bool) -> str:
    rex_session = str(location.get("session_id") or "")

    if not may_label_session(location, area):
        return " Renamed the Rex tab; the session label stays as it is." if renamed_tab else " Rex refused the tab label; carry on with the task."

    with tab_lock():
        home = area_session(area, rex_session)
        closed = kept_in_place(location, home, area) if home and is_alone(location) else moved_tab(location, home)

    if closed:
        return placed_reply(area, renamed_tab, closed)

    renamed_session = renamed("session", "rename", rex_session, area)
    outcomes = {
        (True, True): " Renamed the Rex tab and labelled the session " + json.dumps(area) + ".",
        (True, False): " Labelled the Rex session " + json.dumps(area) + ", but Rex refused the tab label.",
        (False, True): " Renamed the Rex tab, but Rex refused the session label.",
        (False, False): " Rex refused both labels; carry on with the task.",
    }

    return outcomes[(renamed_session, renamed_tab)]


def moved_tab(location: dict[str, Any], home: str) -> str:
    rex_session = str(location.get("session_id") or "")
    rex_window = str(location.get("window_id") or "")

    if not home or not rex_window or not renamed("window", "move", "-s", rex_session, rex_window, "--to", home, "--focus"):
        return ""

    return close_if_empty(location, rex_session)


def place_by_folder(hook_event: dict[str, Any], directory: str) -> None:
    session_id = str(hook_event.get("session_id") or "")

    if event.is_headless() or not session_id or not os.environ.get("REX_BLOCK") or not shutil.which("rex") or not terminal_owner(session_id):
        return

    stored = store(session_id).load()

    if is_orchestrator(stored) or not may_place(stored, PlacedBy.FOLDER):
        return

    area = area_for(directory)

    if area:
        placed(session_id, area, PlacedBy.FOLDER)


def on_cwd_change(hook_event: dict[str, Any]) -> None:
    place_by_folder(hook_event, str(hook_event.get("new_cwd") or ""))


def on_edit(hook_event: dict[str, Any]) -> None:
    tool_input = hook_event.get("tool_input") or {}
    edited = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")

    if not edited:
        return

    existing = next((folder for folder in pathlib.Path(edited).parents if folder.is_dir()), None)

    if existing and main_checkout(str(existing)):
        place_by_folder(hook_event, str(existing))


def may_place(stored: dict[str, Any], placed_by: PlacedBy) -> bool:
    if stored.get("start_area") != "":
        return False

    if placed_by == PlacedBy.FOLDER:
        return stored.get("placed_by") != PlacedBy.FOLDER

    return not stored.get("placed_area")


def with_area(name: str, area: str) -> str:
    parts = name.split(SEPARATOR)
    parts[1 if TICKET_KEY.fullmatch(parts[0]) else 0] = area

    return SEPARATOR.join(parts)


def record_placement(stored: dict[str, Any], area: str, placed_by: PlacedBy) -> None:
    stored.update(area=area, placed_area=area, placed_by=placed_by)
    titles = custom_titles(str(stored.get("transcript") or ""))

    if titles and titles[-1] != stored.get("name"):
        return

    if stored.get("name") and name_area(stored["name"]) != area:
        stored["name"] = with_area(stored["name"], area)
        stored.pop("title_settled", None)
        stored.pop("title_attempts", None)


def placed(session_id: str, area: str, placed_by: PlacedBy) -> str:
    with tab_lock():
        if not may_place(store(session_id).load(), placed_by):
            return ""

        outcome = placed_tab(area)

        if outcome:
            store(session_id).update(lambda stored: record_placement(stored, area, placed_by))

    return outcome


@contextlib.contextmanager
def tab_lock() -> Iterator[None]:
    lock_path = locations.state_directory(TAB_LOCK_NAME) / "lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def placed_tab(area: str) -> str:
    location = rex_location()
    rex_session = str(location.get("session_id") or "")

    if not rex_session:
        return ""

    if is_area_label(rex_session_view(location).get("label"), area):
        return ALREADY_IN_AREA

    home = area_session(area, rex_session)

    if is_alone(location):
        return kept_in_place(location, home, area)

    if not home:
        created = rex_json("new", area, "--shell=none", "--json", "--", "/usr/bin/true")
        home = str(created.get("session_id") or "")

    return moved_tab(location, home)


def window_ids(view: dict[str, Any]) -> list[str]:
    return [str(window.get("window_id")) for window in view.get("windows") or [] if isinstance(window, dict)]


def is_alone(location: dict[str, Any]) -> bool:
    return window_ids(rex_session_view(location)) == [str(location.get("window_id") or "")]


def kept_in_place(location: dict[str, Any], home: str, area: str) -> str:
    rex_session = str(location.get("session_id") or "")
    rex_window = str(location.get("window_id") or "")

    if home:
        for index, window in enumerate(window_ids(rex_json("session", "inspect", home, "--json"))):
            if not renamed("window", "move", "-s", home, window, "--to", rex_session, "--before", rex_window):
                return GATHER_LEFT_OPEN if index else ""

        left = rex_json("session", "inspect", home, "--json")

        if left.get("session_id") != home or left.get("windows") or not renamed("session", "kill", home):
            return GATHER_LEFT_OPEN

    if not renamed("session", "rename", rex_session, area):
        return ""

    return GATHERED if home else LABELLED_IN_PLACE


def close_if_empty(location: dict[str, Any], rex_session: str) -> str:
    left = rex_session_view(location)

    if left.get("session_id") == rex_session and not left.get("windows") and renamed("session", "kill", rex_session):
        return "closed the empty one"

    return "left the old session open"


def area_session(area: str, current: str = "") -> str:
    sessions = rex_json("session", "list", "--json").get("sessions")
    matching = [str(session.get("session_id")) for session in sessions or [] if isinstance(session, dict) and is_area_label(session.get("label"), area)]

    return max((session for session in matching if session != current), default="")


def may_label_session(location: dict[str, Any], area: str) -> bool:
    label = rex_session_view(location).get("label")

    return bool(area) and isinstance(label, str) and saved_label(str(location.get("session_id") or "")) == (label, 1)


def server_snapshot() -> pathlib.Path | None:
    server = os.environ.get("REX_SERVER", "")

    if not server.startswith(UNIX_SERVER):
        return None

    servers = pathlib.Path(urllib.parse.unquote(server.removeprefix(UNIX_SERVER))).parent / "servers"
    matches = [runtime.parent for runtime in servers.glob("*/runtime.json") if runtime_endpoint(runtime) == server]

    return matches[0] / "snapshot" / "snapshot.db" if len(matches) == 1 else None


def runtime_endpoint(runtime: pathlib.Path) -> str:
    try:
        recorded = json.loads(runtime.read_text())
    except (OSError, ValueError):
        return ""

    return str(recorded.get("endpoint") or "") if isinstance(recorded, dict) else ""


def saved_label(rex_session: str) -> tuple[Any, ...]:
    snapshot = server_snapshot()

    if not rex_session or not snapshot or not snapshot.is_file():
        return ()

    try:
        with contextlib.closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True, timeout=REX_TIMEOUT_SECONDS)) as connection:
            row = connection.execute("select label, label_is_default from sessions where id = ?", (rex_session,)).fetchone()
    except sqlite3.Error:
        return ()

    return tuple(row) if row else ()


def count_rejection(stored: dict[str, Any]) -> int:
    stored["rejections"] = stored.get("rejections", 0) + 1

    return stored["rejections"]


def refusal(session_id: str, name: str) -> str:
    stored = store(session_id).load()

    if event.is_headless():
        return "Headless and SDK sessions are not named."

    caller = os.environ.get("CLAUDE_CODE_SESSION_ID", "")

    if caller and caller != session_id:
        return json.dumps(session_id) + " is not this session's id; run the command again with " + json.dumps(caller) + "."

    if stored.get("name"):
        return "This session is already named " + json.dumps(stored["name"]) + "; only the user renames it."

    if named_by_user(session_id, str(stored.get("transcript") or "")):
        return "The user already named this session; leave the name as it is."

    found = problem(name)

    if not found:
        return ""

    message = "Rejected " + json.dumps(name) + ": " + found + "."

    if store(session_id).update(count_rejection) >= REJECTION_LIMIT:
        return message + " The session stays unnamed; carry on with the task."

    return message + " Try once more in the format " + FORMAT + ", such as " + EXAMPLES + ". " + RULES


def set_name(session_id: str, name: str) -> int:
    if not session_id.strip():
        print("A session id is required.", file=sys.stderr)
        return USAGE_STATUS

    refused = refusal(session_id, name)

    if refused:
        print(refused, file=sys.stderr)
        return 1

    store(session_id).merge({"name": name})
    print("Named the session " + json.dumps(name) + ". The session title changes at the next prompt." + rename_rex(session_id, name))

    return 0


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["set"] and len(arguments) == SET_ARGUMENT_COUNT:
        return set_name(arguments[1], arguments[2])

    if arguments[:1] == ["prompt"]:
        on_prompt(event.read_event())
        return 0

    if arguments[:1] == ["start"]:
        on_start(event.read_event())
        return 0

    if arguments[:1] == ["cwd"]:
        on_cwd_change(event.read_event())
        return 0

    if arguments[:1] == ["edit"]:
        on_edit(event.read_event())
        return 0

    print("usage: session-name.sh start|prompt|cwd|edit < event | session-name.sh set <session-id> '<name>'", file=sys.stderr)

    return USAGE_STATUS
