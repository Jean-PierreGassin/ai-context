from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from typing import Any

from agent_hooks import event, locations

NAME = "hook-health"
LOG_LIMIT_BYTES = 5 * 1024 * 1024
STALE_AFTER_SECONDS = 60 * 60
ABANDONED_AFTER_SECONDS = 24 * 60 * 60
MILLISECONDS_PER_SECOND = 1000
CONTEXT_EVENTS = {"PreToolUse", "PostToolUse"}
STAGE_MILLISECONDS: dict[str, int] = {}


@dataclass(frozen=True)
class Hook:
    label: str
    crash_decision: str


@dataclass(frozen=True)
class Run:
    hook: str
    session: str
    repository: str
    started: float
    pid: int


def directory() -> pathlib.Path:
    return locations.state_directory(NAME)


def log_path() -> pathlib.Path:
    return directory() / "runs.jsonl"


def previous_log_path() -> pathlib.Path:
    return directory() / "runs.1.jsonl"


def running_directory() -> pathlib.Path:
    return directory() / "running"


def timestamp(seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def append(entry: dict[str, Any]) -> None:
    path = log_path()

    try:
        path.parent.mkdir(parents=True, exist_ok=True)

        if path.exists() and path.stat().st_size >= LOG_LIMIT_BYTES:
            os.replace(path, previous_log_path())

        with open(path, "a") as log:
            log.write(json.dumps(entry, separators=(",", ":")) + "\n")
    except OSError:
        return


def record(run: Run, outcome: str, error: str = "") -> None:
    duration = time.time() - run.started
    entry = {"time": timestamp(run.started), "hook": run.hook, "session": run.session, "repository": run.repository, "duration_ms": round(duration * MILLISECONDS_PER_SECOND), "outcome": outcome}

    if STAGE_MILLISECONDS:
        entry["stages"] = dict(STAGE_MILLISECONDS)

    append({**entry, "error": error} if error else entry)


@contextlib.contextmanager
def timed(stage: str) -> Iterator[None]:
    started = time.time()

    try:
        yield
    finally:
        STAGE_MILLISECONDS[stage] = STAGE_MILLISECONDS.get(stage, 0) + round((time.time() - started) * MILLISECONDS_PER_SECOND)


def marker_path(pid: int) -> pathlib.Path:
    return running_directory() / (str(pid) + ".json")


def mark_running(run: Run) -> None:
    try:
        running_directory().mkdir(parents=True, exist_ok=True)
        marker_path(run.pid).write_text(json.dumps(asdict(run)))
    except OSError:
        return


def clear_running(run: Run) -> None:
    try:
        marker_path(run.pid).unlink()
    except OSError:
        return


def is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True

    return True


def read_marker(path: pathlib.Path) -> Run | None:
    try:
        return Run(**json.loads(path.read_text()))
    except (OSError, ValueError, TypeError):
        return None


def unfinished_runs(session: str | None = None) -> list[tuple[pathlib.Path, Run]]:
    try:
        paths = list(running_directory().iterdir())
    except OSError:
        return []

    runs = [(path, read_marker(path)) for path in paths if path.suffix == ".json"]
    now = time.time()

    def is_unfinished(run: Run) -> bool:
        if session is not None and run.session != session:
            return run.started < now - ABANDONED_AFTER_SECONDS

        return run.pid != os.getpid() and (run.started < now - STALE_AFTER_SECONDS or not is_alive(run.pid))

    return [(path, run) for path, run in runs if run and is_unfinished(run)]


def reap_unfinished(session: str) -> list[Run]:
    reaped = []

    for path, run in unfinished_runs(session):
        try:
            path.unlink()
        except OSError:
            continue

        record(run, "timed out")
        reaped.append(run)

    return [run for run in reaped if run.session == session]


def read_event(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}

    return parsed if isinstance(parsed, dict) else {}


def outcome(output: str) -> str:
    if not output.strip():
        return "pass"

    result = read_event(output)
    specific = result.get("hookSpecificOutput")
    decision = specific.get("permissionDecision") if isinstance(specific, dict) else None

    return "blocked" if result.get("decision") == "block" or decision == "deny" else "findings"


def with_notice(output: str, event_name: str, notice: str) -> str:
    if not notice:
        return output

    result = read_event(output) if output.strip() else {}

    if output.strip() and not result:
        return output

    result["systemMessage"] = "\n\n".join(filter(None, [result.get("systemMessage"), notice]))

    if event_name in CONTEXT_EVENTS:
        specific = result.setdefault("hookSpecificOutput", {"hookEventName": event_name})
        specific["additionalContext"] = "\n\n".join(filter(None, [specific.get("additionalContext"), notice]))

    return json.dumps(result)


def first_in_session(session: str, report_key: str) -> bool:
    from agent_hooks.reported_once import ReportedOnce

    try:
        return ReportedOnce(NAME, session).is_first(report_key)
    except OSError:
        return True


def crash_notice(hook: Hook, error: str) -> str:
    return "The " + hook.label + " check crashed (" + error + "); it did not run. Its runs are logged in " + str(log_path()) + "."


def timeout_notice(run: Run) -> str:
    return "The " + run.hook + " check that started at " + timestamp(run.started) + " did not finish, usually because it reached its timeout, so its result is missing."


CRASH_REASONS = {
    "deny": "so it is blocked. Retry it; if this keeps happening, stop and ask the user.",
    "ask": "so the user decides.",
}


def crash_decision(hook: Hook, event_name: str, error: str) -> str:
    reason = "The " + hook.label + " guard could not check this command (" + error + "), " + CRASH_REASONS[hook.crash_decision]
    decision = {"hookEventName": event_name, "permissionDecision": hook.crash_decision, "permissionDecisionReason": reason}

    return json.dumps({"hookSpecificOutput": decision})


def call(run_hook: Callable[[], int]) -> tuple[int, str, str]:
    captured = io.StringIO()
    real_stdout = sys.stdout
    sys.stdout = captured

    try:
        return run_hook(), captured.getvalue(), ""
    except Exception as exception:
        return 0, "", type(exception).__name__
    finally:
        sys.stdout = real_stdout


def finished_output(hook: Hook, hook_event: dict[str, Any], current: Run, output: str, error: str) -> str:
    event_name = str(hook_event.get("hook_event_name") or "")
    report_session = event.session_name(hook_event)
    notices = []

    if not error:
        record(current, outcome(output))
    elif hook.crash_decision:
        record(current, "crashed", error)
        output = crash_decision(hook, event_name, error)
    else:
        record(current, "crashed", error)

        if first_in_session(report_session, hook.label + " crashed"):
            notices.append(crash_notice(hook, error))

    notices += [timeout_notice(reaped) for reaped in reap_unfinished(current.session) if first_in_session(report_session, reaped.hook + " timed out")]

    return with_notice(output, event_name, "\n\n".join(notices))


def run(hook: Hook, run_hook: Callable[[], int]) -> int:
    raw = sys.stdin.read()
    hook_event = read_event(raw)
    repository = os.environ.get("CLAUDE_PROJECT_DIR") or str(hook_event.get("cwd") or os.getcwd())
    current = Run(hook.label, str(hook_event.get("session_id") or ""), repository, time.time(), os.getpid())
    parent = os.getppid()
    sys.stdin = io.StringIO(raw)
    mark_running(current)
    status, output, error = call(run_hook)

    if os.getppid() != parent:
        return status

    clear_running(current)
    sys.stdout.write(finished_output(hook, hook_event, current, output, error))

    return status
