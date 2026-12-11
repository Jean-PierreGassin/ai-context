#!/usr/bin/env python3
from __future__ import annotations

import argparse
import dataclasses
import datetime
import fcntl
import importlib
import os
import pathlib
import re
import selectors
import signal
import subprocess
import sys
import time
from typing import IO, Any

SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
brief = importlib.import_module("brief")
intake = importlib.import_module("intake")
sessions = importlib.import_module("sessions")
work_hours = importlib.import_module("work_hours")
state = board.state
locations = board.locations

SESSIONS_SOURCE = "sessions"
PULLS_SOURCE = "pr"
TICK_SOURCE = "tick"
FAILED_SOURCE = "failed"
RECOVERED_SOURCE = "recovered"
LOG_SOURCE = "log"
START_NOW = 0.0
REASON_SEPARATOR = ": "


def quiet_directory() -> pathlib.Path:
    folder = "quiet-loop"

    return locations.state_directory(board.STATE_NAME) / folder


def memory_store() -> state.JsonStore:
    name = "memory"

    return state.JsonStore(board.STATE_NAME, name, quiet_directory())


def log_store() -> state.JsonStore:
    name = "log"

    return state.JsonStore(board.STATE_NAME, name, quiet_directory())


def recent_quiet() -> list[dict[str, Any]]:
    return [entry for entry in log_store().load().get("lines", []) if isinstance(entry, dict)]


def first_time(memory: dict[str, Any], *parts: str) -> bool:
    kept = 2000
    key = "\x1f".join(parts)
    reported = memory.setdefault("reported", [])

    if key in reported:
        return False

    reported.append(key)
    del reported[:-kept]

    return True


def close_seen(area: str, name: str) -> bool | None:
    live = sessions.live_tabs()

    if live is None:
        return None

    windows = [window["window_id"] for stored in board.load_all(area) for window in stored.get("windows", []) if window.get("label") == name]

    return not windows or any(window not in live for window in windows)


def closed_for_real(memory: dict[str, Any], area: str, name: str, line: str) -> bool:
    seen = close_seen(area, name)
    pending = memory.setdefault("pending_closes", [])

    if seen is None and line not in pending:
        pending.append(line)

    return bool(seen)


def confirmed_closes(memory: dict[str, Any]) -> list[str]:
    seen = {line: close_seen(*line.split(board.SEPARATOR, 2)[:2]) for line in memory.get("pending_closes", [])}
    memory["pending_closes"] = [line for line, closed in seen.items() if closed is None]

    return [line for line, closed in seen.items() if closed]


def tab_needs(memory: dict[str, Any], line: str) -> bool:
    own_tab_states = {"blocked", "error", "done", "idle", sessions.NO_AGENT, sessions.CLOSED}
    user_tab_states = {"blocked", "error"}
    result = re.compile("^(?:" + "|".join(board.OUTCOMES) + "): ")

    if line.count(board.SEPARATOR) < 2:
        return False

    area, name, rest = line.split(board.SEPARATOR, 2)

    if result.match(rest):
        return True

    tab_state, _, owner = rest.partition(board.SEPARATOR)

    if owner == board.tab_owner({"adopted": True}):
        return tab_state in user_tab_states

    if tab_state != sessions.CLOSED:
        return tab_state in own_tab_states

    return closed_for_real(memory, area, name, line)


def intake_needs(line: str) -> bool:
    github_line = "github" + board.SEPARATOR
    pull_path = "/pull/"

    if line.startswith(github_line):
        return pull_path in line.rsplit(board.SEPARATOR, 1)[-1]

    return bool(line.strip())


def head_of(repository: str, number: str) -> str:
    answer = intake.run_json(["gh", "pr", "view", number, "-R", repository, "--json", "headRefOid"])

    return str(answer.get("headRefOid") or "") if isinstance(answer, dict) else ""


def is_bot(memory: dict[str, Any], login: str) -> bool:
    bot_type = "Bot"
    bots = memory.setdefault("bots", [])

    if login in bots:
        return True

    answer = intake.run_json(["gh", "api", "users/" + login + "[bot]"])
    found = isinstance(answer, dict) and answer.get("type") == bot_type
    bots += [login] if found else []

    return found


def review_pulls() -> set[str]:
    review_track = "Review - "

    return {pull for stored in board.load_all() for track in stored.get("tracks", []) if track["id"].startswith(review_track) for pull in track.get("pull_requests", [])}


def feedback_needs(memory: dict[str, Any], label: str, feedback: re.Match[str], head: str) -> bool:
    reopened_thread = "unresolved thread"

    if not first_time(memory, "url", feedback["url"], *([head] if feedback["kind"] == reopened_thread else [])):
        return False

    if not head or not is_bot(memory, feedback["login"]):
        return True

    return first_time(memory, "bot", label, feedback["login"], head)


def pull_needs(memory: dict[str, Any], line: str) -> bool:
    pull_line = re.compile(r"^(?P<label>(?P<repository>[\w.-]+/[\w.-]+)#(?P<number>\d+)): (?P<text>.+)$")
    feedback_line = re.compile(r"^(?P<kind>review \(\w+\)|comment|review comment|unresolved thread) by (?P<login>\S+)(?: on .+?)? (?P<url>https?://\S+)$")
    trailing_url = re.compile(r"\s+https?://\S+$")
    watcher_actions = ("requested a review with ", "resolved ", "reopened the thread on ")
    ended_texts = {"merged", "closed"}
    found = pull_line.match(line)

    if not found or found["text"].startswith(watcher_actions):
        return False

    if found["label"] in review_pulls():
        return found["text"] in ended_texts

    head = head_of(found["repository"], found["number"])
    feedback = feedback_line.match(found["text"])

    if feedback:
        return feedback_needs(memory, found["label"], feedback, head)

    return not head or first_time(memory, "event", found["label"], trailing_url.sub("", found["text"]), head)


def brief_due(memory: dict[str, Any], now: datetime.datetime) -> bool:
    brief_hour = 7
    day = now.strftime("%Y-%m-%d")

    if now.hour < brief_hour or memory.get("brief_day") == day or brief.written_on(now):
        return False

    memory["brief_day"] = day

    return True


def failure_lines(memory: dict[str, Any], line: str) -> list[str]:
    name, _, reason = line.partition(REASON_SEPARATOR)
    counts = memory.setdefault("failures", {})
    counts[name] = counts.get(name, 0) + 1

    failures_to_report = 3

    return [name + " failed " + str(failures_to_report) + " times in a row: " + reason] if counts[name] == failures_to_report else []


def judged(memory: dict[str, Any], source: str, line: str) -> list[str]:
    brief_line = "brief due: run brief.py --once-a-day"

    if source == TICK_SOURCE:
        return [*confirmed_closes(memory), *([brief_line] if brief_due(memory, datetime.datetime.fromisoformat(line)) else [])]

    if source == FAILED_SOURCE:
        return failure_lines(memory, line)

    if source == LOG_SOURCE:
        return []

    if source == RECOVERED_SOURCE:
        memory.setdefault("failures", {}).pop(line, None)
        return []

    needs = {SESSIONS_SOURCE: tab_needs, PULLS_SOURCE: pull_needs}.get(source, lambda _memory, text: intake_needs(text))

    return [line] if needs(memory, line) else []


def keep_quiet(lines: list[str]) -> None:
    kept = 20

    def add(log: dict[str, Any]) -> None:
        log["lines"] = [*log.get("lines", []), *({"at": time.time(), "line": line} for line in lines)][-kept:]

    if lines:
        log_store().update(add)


def take(entries: list[tuple[str, str]]) -> list[str]:
    unlogged = {TICK_SOURCE, RECOVERED_SOURCE}

    if not entries:
        return []

    results = memory_store().update(lambda memory: [(source, line, judged(memory, source, line)) for source, line in entries])
    printed = [needed for _, _, lines in results for needed in lines]
    keep_quiet([line for source, line, lines in results if not lines and source not in unlogged and line.strip()])
    print(*printed, sep="\n", end="\n" if printed else "", flush=True)

    return printed


def wanted_pulls() -> list[str]:
    stored = board.load_all()
    open_tracks = {window.get("track") for each in stored for window in each.get("windows", [])}

    return sorted({pull for each in stored for track in each.get("tracks", []) if track["id"] not in open_tracks for pull in track.get("pull_requests", [])})


def ran(source: str, command: list[str]) -> tuple[list[tuple[str, str]], subprocess.CompletedProcess[str] | None]:
    timeout_seconds = 120

    try:
        finished = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout_seconds, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return [(FAILED_SOURCE, source + REASON_SEPARATOR + str(error))], None

    problems = finished.stderr.strip().splitlines()

    if finished.returncode == 0:
        return [(RECOVERED_SOURCE, source)], finished

    reason = problems[-1].removeprefix(source + ".py" + REASON_SEPARATOR).removeprefix(source + REASON_SEPARATOR) if problems else "exit " + str(finished.returncode)

    return [(FAILED_SOURCE, source + REASON_SEPARATOR + reason)], finished


@dataclasses.dataclass
class Child:
    source: str
    process: subprocess.Popen[bytes]
    started: float
    pending: dict[int, bytearray]
    printed: list[str] = dataclasses.field(default_factory=list)
    problem: str = ""
    stopped: bool = False


class QuietLoop:
    def __init__(self, deadline_seconds: float) -> None:
        self.selector = selectors.DefaultSelector()
        self.children: dict[str, Child] = {}
        self.next_start = {SESSIONS_SOURCE: START_NOW, PULLS_SOURCE: START_NOW}
        self.next_intake = START_NOW
        self.next_pulls = START_NOW
        self.pulls: list[str] = []
        self.finished_pulls: list[str] | None = None
        self.end = time.monotonic() + deadline_seconds
        self.stopping = False

    def start(self, source: str, command: list[str]) -> None:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
        child = Child(source, process, time.monotonic(), {})

        for stream in (process.stdout, process.stderr):
            child.pending[stream.fileno()] = bytearray()
            self.selector.register(stream, selectors.EVENT_READ, data=child)

        self.children[source] = child

    def lines_from(self, child: Child, stream: IO[bytes], final: bool) -> list[tuple[str, str]]:
        read_bytes = 65536
        chunk = stream.read() if final else os.read(stream.fileno(), read_bytes)
        pending = child.pending[stream.fileno()]
        pending.extend(chunk)
        *lines, rest = pending.split(b"\n")
        pending[:] = rest
        lines += [rest] if (final or not chunk) and rest else []

        if final or not chunk:
            self.selector.unregister(stream)

        texts = [line.decode("utf-8", "replace") for line in lines]

        if stream is child.process.stderr:
            child.problem = next((text for text in reversed(texts) if text.strip()), child.problem)
            return [(LOG_SOURCE, text) for text in texts]

        child.printed += texts

        return [(child.source, text) for text in texts]

    def read_ready(self, wait_seconds: float) -> list[tuple[str, str]]:
        if not self.selector.get_map():
            time.sleep(wait_seconds)
            return []

        ready = self.selector.select(timeout=wait_seconds)

        return [entry for key, _ in ready for entry in self.lines_from(key.data, key.fileobj, final=False)]

    def drain(self, child: Child) -> list[tuple[str, str]]:
        registered = {key.fd for key in self.selector.get_map().values()}
        streams = [stream for stream in (child.process.stdout, child.process.stderr) if stream.fileno() in registered]

        return [entry for stream in streams for entry in self.lines_from(child, stream, final=True)]

    def ended(self, child: Child) -> list[tuple[str, str]]:
        names = {SESSIONS_SOURCE: "watch-sessions", PULLS_SOURCE: "watch-prs"}
        timed_out_status = 3
        settled_statuses = {0, timed_out_status}
        nothing_left = "nothing left to watch"
        entries = self.drain(child)
        name = names[child.source]
        status = child.process.wait()
        settled = status in settled_statuses
        restart_floor_seconds = 30.0
        quick = time.monotonic() - child.started < restart_floor_seconds
        self.next_start[child.source] = child.started + restart_floor_seconds if quick and not (settled and child.printed) else START_NOW
        self.finished_pulls = self.pulls if any(line.startswith(nothing_left) for line in child.printed) else self.finished_pulls
        del self.children[child.source]
        reason = child.problem.removeprefix(name + REASON_SEPARATOR) or "exit " + str(status)
        entries += [] if child.stopped else [(RECOVERED_SOURCE, name) if settled else (FAILED_SOURCE, name + REASON_SEPARATOR + reason)]

        return entries + (self.arranged() if child.source == SESSIONS_SOURCE and not self.stopping else [])

    def reap(self) -> list[tuple[str, str]]:
        return [entry for child in list(self.children.values()) if child.process.poll() is not None for entry in self.ended(child)]

    def arranged(self) -> list[tuple[str, str]]:
        entries, _ = ran("arrange", [sys.executable, str(SCRIPT_PATH.parent / "arrange.py")])

        return entries

    def read_intake(self) -> list[tuple[str, str]]:
        every_seconds = 300
        configured, invalid = intake.sources()
        self.next_intake = time.monotonic() + every_seconds

        if not configured and not invalid:
            return []

        intake_source = "intake"
        entries, finished = ran(intake_source, [sys.executable, str(SCRIPT_PATH.parent / "intake.py")])

        return [*((intake_source, line) for line in (finished.stdout.splitlines() if finished else [])), *entries]

    def halt(self, child: Child) -> None:
        child.stopped = True
        child.process.terminate()

    def keep_pulls(self) -> None:
        every_seconds = 60
        self.next_pulls = time.monotonic() + every_seconds
        wanted = wanted_pulls()
        child = self.children.get(PULLS_SOURCE)

        if wanted != self.pulls and child:
            self.halt(child)

        self.pulls = wanted

    def start_due(self) -> None:
        sessions_timeout = "300"
        pulls_timeout = "10m"
        watch_prs = SCRIPT_PATH.parents[2] / "watch-pr" / "scripts" / "watch-prs.py"
        now = time.monotonic()

        if SESSIONS_SOURCE not in self.children and now >= self.next_start[SESSIONS_SOURCE]:
            self.start(SESSIONS_SOURCE, [sys.executable, str(SCRIPT_PATH.parent / "watch-sessions.py"), "--timeout", sessions_timeout])

        pulls_due = PULLS_SOURCE not in self.children and now >= self.next_start[PULLS_SOURCE]

        if pulls_due and self.pulls and self.pulls != self.finished_pulls:
            self.start(PULLS_SOURCE, [sys.executable, str(watch_prs), "--state-key", board.STATE_NAME, "--until-green", "--timeout", pulls_timeout, *self.pulls])

    def cycle(self) -> None:
        tick_seconds = 5.0

        if time.monotonic() >= self.next_pulls:
            self.keep_pulls()

        self.start_due()
        entries = self.read_intake() if time.monotonic() >= self.next_intake else []
        entries += self.read_ready(min(tick_seconds, max(self.end - time.monotonic(), 0)))
        entries += self.reap()
        take([*entries, (TICK_SOURCE, datetime.datetime.now().astimezone().isoformat())])

    def cycle_unless_paused(self) -> work_hours.Pause | None:
        pause = work_hours.pause_at(datetime.datetime.now())

        if not pause:
            self.cycle()

        return pause

    def stop(self) -> None:
        wait_seconds = 10
        self.stopping = True

        for child in self.children.values():
            self.halt(child)

        for child in list(self.children.values()):
            try:
                child.process.wait(timeout=wait_seconds)
            except subprocess.TimeoutExpired:
                child.process.kill()

        take(self.reap())

    def run(self) -> int:
        for signal_number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(signal_number, lambda *_: setattr(self, "stopping", True))

        pause = None

        try:
            while time.monotonic() < self.end and not self.stopping and not pause:
                pause = self.cycle_unless_paused()
        finally:
            self.stop()

        if not pause:
            return 0

        print(pause.line, flush=True)

        return pause.status


def filter_lines() -> int:
    entries = [tuple(line.rstrip("\n").split("\t", 1)) for line in sys.stdin if "\t" in line]
    take([(source, line) for source, line in entries])

    return 0


def run_alone(deadline_seconds: float) -> int:
    lock_name = "running.lock"
    quiet_directory().mkdir(parents=True, exist_ok=True)

    with open(quiet_directory() / lock_name, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("quiet-loop: another quiet loop is already running", file=sys.stderr)
            return 1

        return QuietLoop(deadline_seconds).run()


def main(arguments: list[str]) -> int:
    default_deadline_seconds = 1500
    options = argparse.ArgumentParser(description="Run the session, PR and intake watchers and print a line only for what needs the orchestrator.")
    options.add_argument("command", nargs="?", choices=["filter"], help="filter: judge '<source>\\t<line>' lines from stdin instead of watching")
    options.add_argument("--deadline", type=float, default=default_deadline_seconds, help="seconds to run before exiting quietly")
    chosen = options.parse_args(arguments)

    return filter_lines() if chosen.command else run_alone(chosen.deadline)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
