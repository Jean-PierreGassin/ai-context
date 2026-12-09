#!/usr/bin/env python3
"""Watch pull requests with gh and exit at the first event that needs the session."""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import fcntl
import fnmatch
import importlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import datetime
from typing import Any

INSTALL_ROOT_DEPTH = 4
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))

locations = importlib.import_module("agent_hooks.locations")
review_trigger = importlib.import_module("agent_hooks.review_trigger")

PROGRAM = "watch-prs"
CONFIG_NAME = "watch-pr"
EVENT_STATUS = 0
ERROR_STATUS = 2
TIMEOUT_STATUS = 3
DEFAULT_INTERVAL = "30s"
DEFAULT_MAXIMUM_INTERVAL = "5m"
DEFAULT_TIMEOUT = "2h"
BACKOFF_FACTOR = 1.5
RATE_LIMIT_MARGIN_SECONDS = 60
CLOCK_SKEW_SECONDS = 60
GH_ATTEMPTS = 3
GH_RETRY_SECONDS = 10
GH_TIMEOUT_SECONDS = 60
SECONDS_PER_MINUTE = 60
SHORT_SHA_LENGTH = 7
DEFAULT_HOST = "github.com"
OPEN = "OPEN"
CONFLICTING = "CONFLICTING"
CHANGES_REQUESTED = "CHANGES_REQUESTED"
PENDING_REVIEW = "PENDING"
GREEN = "green: checks passed and reviews settled"
STILL_LIMITED = "the reviewer is still rate limited after the review was requested again; not requesting again"
UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600}
DURATION = re.compile(r"(\d+(?:\.\d+)?)([smh]?)")
PULL_URL = re.compile(r"https?://(?P<host>[\w.-]+)/(?P<owner>[\w.-]+)/(?P<name>[\w.-]+)/pull/(?P<number>\d+)(?:[/?#].*)?")
PULL_REFERENCE = re.compile(r"(?P<owner>[\w.-]+)/(?P<name>[\w.-]+)#(?P<number>\d+)")
PULL_NUMBER = re.compile(r"#?(?P<number>\d+)")
REPOSITORY = re.compile(r"(?:(?P<host>[\w.-]+)/)?(?P<owner>[\w.-]+)/(?P<name>[\w.-]+)")
FILE_UNSAFE = re.compile(r"[^\w.-]")
FAILED_CONCLUSIONS = frozenset({"FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"})
FAILED_STATES = frozenset({"FAILURE", "ERROR"})
PENDING_STATES = frozenset({"PENDING", "EXPECTED"})
PASSED_CONCLUSIONS = frozenset({"SUCCESS", "NEUTRAL", "SKIPPED"})
APPROVAL_STATUSES = frozenset({"WAITING"})
APPROVAL_DESCRIPTION = re.compile(r"on hold|approv", re.IGNORECASE)
RATE_LIMIT = re.compile(r"limit", re.IGNORECASE)
RATE_LIMIT_WAIT = re.compile(r"(?:please\s+wait|available\s+in|try\s+again\s+in|retry\s+in)\W*(?P<span>\d[^*.\n]*)", re.IGNORECASE)
DURATION_PART = re.compile(r"(\d+)\s*(hour|hr|minute|min|second|sec)s?\b", re.IGNORECASE)
DURATION_UNITS = {"hour": 3600, "hr": 3600, "minute": 60, "min": 60, "second": 1, "sec": 1}
MENTION = re.compile(r"@(?P<login>[\w-]+)")
BOT_SUFFIX = "[bot]"
QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  viewer { login }
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      state mergeable headRefOid reviewDecision
      commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
        __typename
        ... on CheckRun { name status conclusion detailsUrl isRequired(pullRequestNumber: $number) }
        ... on StatusContext { context state description targetUrl isRequired(pullRequestNumber: $number) }
      } } } } } }
      comments(last: 100) { nodes { id author { __typename login } createdAt updatedAt body url } }
      reviews(last: 100) { nodes { id author { __typename login } state submittedAt url commit { oid } } }
      reviewThreads(last: 100) { nodes { id isResolved path comments(last: 50) { nodes { id author { __typename login } createdAt url } } } }
    }
  }
}
"""


class WatchError(Exception):
    pass


class GhRefused(WatchError):
    pass


class Clock:
    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        time.sleep(max(seconds, 0))


@dataclasses.dataclass(frozen=True)
class Pull:
    host: str
    owner: str
    name: str
    number: int

    @property
    def label(self) -> str:
        return f"{self.owner}/{self.name}#{self.number}"

    @property
    def repository(self) -> str:
        prefix = "" if self.host == DEFAULT_HOST else self.host + "/"
        return f"{prefix}{self.owner}/{self.name}"


@dataclasses.dataclass(frozen=True)
class Check:
    name: str
    pending: bool
    failed: bool
    passed: bool
    awaits_approval: bool
    required: bool
    outcome: str
    url: str


@dataclasses.dataclass(frozen=True)
class Note:
    identifier: str
    author: str
    is_bot: bool
    updated: float
    body: str
    url: str
    state: str = ""
    commit: str = ""


@dataclasses.dataclass(frozen=True)
class Thread:
    identifier: str
    resolved: bool
    path: str
    comments: tuple[Note, ...]


@dataclasses.dataclass(frozen=True)
class Snapshot:
    viewer: str
    state: str
    mergeable: str
    head: str
    decision: str
    checks: tuple[Check, ...]
    comments: tuple[Note, ...]
    reviews: tuple[Note, ...]
    threads: tuple[Thread, ...]

    def is_other(self, note: Note) -> bool:
        return note.is_bot or note.author != self.viewer


@dataclasses.dataclass
class Request:
    head: str
    posted: float | None = None
    reposted: float | None = None
    reported: float | None = None


def duration(text: str) -> float:
    match = DURATION.fullmatch(text.strip())

    if not match:
        raise argparse.ArgumentTypeError(f"{text!r} is not a duration such as 30s, 5m or 2h")

    return float(match[1]) * UNIT_SECONDS[match[2]]


def spoken(seconds: float) -> str:
    for unit in ("h", "m"):
        if seconds >= UNIT_SECONDS[unit]:
            return f"{seconds / UNIT_SECONDS[unit]:g}{unit}"

    return f"{seconds:g}s"


def parse_pull(text: str, repository: str | None) -> Pull:
    for pattern in (PULL_URL, PULL_REFERENCE):
        match = pattern.fullmatch(text)

        if match:
            return Pull(match.groupdict().get("host") or DEFAULT_HOST, match["owner"], match["name"], int(match["number"]))

    number = PULL_NUMBER.fullmatch(text)
    named = REPOSITORY.fullmatch(repository or "")

    if number and named:
        return Pull(named["host"] or DEFAULT_HOST, named["owner"], named["name"], int(number["number"]))

    raise ValueError(f"cannot read {text!r} as a pull request: use owner/repo#N, a pull request URL, or N with -R owner/repo")


def config_lines(name: str) -> list[str]:
    config = locations.config_file(name)

    if not config.is_file():
        return []

    lines = (line.strip() for line in config.read_text(encoding="utf-8").splitlines())

    return [line for line in lines if line and not line.startswith("#")]


def parse_options(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Exit at the first event on any watched pull request.")
    parser.add_argument("pulls", nargs="+", metavar="PR", help="owner/repo#N, a pull request URL, or N with -R")
    parser.add_argument("-R", "--repo", help="[HOST/]OWNER/REPO for pull requests given by number")
    parser.add_argument("--until-green", action="store_true", help="also exit once checks pass and reviews are settled")
    parser.add_argument("--ignore-check", action="append", default=[], metavar="GLOB", help="check names that never block or count")
    parser.add_argument("--request-review", action="store_true", help="post the review trigger once per head commit")
    parser.add_argument("--trigger", help="the review trigger to post; the first configured one by default")
    parser.add_argument("--interval", type=duration, default=DEFAULT_INTERVAL, help="first poll interval (default 30s)")
    parser.add_argument("--max-interval", type=duration, default=DEFAULT_MAXIMUM_INTERVAL, help="longest poll interval (default 5m)")
    parser.add_argument("--timeout", type=duration, default=DEFAULT_TIMEOUT, help="give up after this long (default 2h)")
    options = parser.parse_args(arguments)

    try:
        options.pulls = list(dict.fromkeys(parse_pull(text, options.repo) for text in options.pulls))
    except ValueError as error:
        parser.error(str(error))

    options.ignore = [*config_lines(CONFIG_NAME), *options.ignore_check]

    if options.request_review:
        configured = review_trigger.ordered_triggers()
        options.trigger = options.trigger or next(iter(configured), "")

        if options.trigger not in configured:
            parser.error(f"{options.trigger!r} is not a configured review trigger")

    return options


def gh_once(arguments: list[str]) -> str:
    command = "gh " + " ".join(arguments[:2])

    try:
        completed = subprocess.run(["gh", *arguments], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False, timeout=GH_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as failure:
        raise WatchError(f"{command} did not answer within {GH_TIMEOUT_SECONDS}s") from failure
    except OSError as failure:
        raise WatchError("gh could not run: " + str(failure)) from failure

    if completed.returncode != 0:
        raise GhRefused(completed.stderr.strip() or command + " failed")

    return completed.stdout


def run_gh(arguments: list[str], clock: Clock) -> str:
    for attempt in range(1, GH_ATTEMPTS):
        try:
            return gh_once(arguments)
        except WatchError:
            clock.sleep(GH_RETRY_SECONDS * attempt)

    return gh_once(arguments)


def timestamp(text: Any) -> float:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp() if text else 0


def nodes(container: Any, key: str) -> list[dict[str, Any]]:
    return ((container or {}).get(key) or {}).get("nodes") or []


def note(node: dict[str, Any]) -> Note:
    author = node.get("author") or {}
    login = str(author.get("login") or "ghost")
    is_bot = author.get("__typename") == "Bot" or login.endswith(BOT_SUFFIX)
    updated = timestamp(node.get("updatedAt") or node.get("submittedAt") or node.get("createdAt"))
    commit = str((node.get("commit") or {}).get("oid") or "")

    return Note(str(node.get("id")), login.removesuffix(BOT_SUFFIX), is_bot, updated, str(node.get("body") or ""), str(node.get("url") or ""), str(node.get("state") or ""), commit)


def check(node: dict[str, Any]) -> Check:
    required = bool(node.get("isRequired"))

    if node.get("__typename") == "StatusContext":
        state = str(node.get("state") or "")
        on_hold = state == "PENDING" and bool(APPROVAL_DESCRIPTION.search(str(node.get("description") or "")))

        return Check(str(node.get("context")), state in PENDING_STATES, state in FAILED_STATES, state == "SUCCESS", on_hold, required, state.lower(), str(node.get("targetUrl") or ""))

    status = str(node.get("status") or "")
    conclusion = str(node.get("conclusion") or "")

    return Check(str(node.get("name")), status != "COMPLETED", conclusion in FAILED_CONCLUSIONS, conclusion in PASSED_CONCLUSIONS, status in APPROVAL_STATUSES, required, (conclusion or status).lower(), str(node.get("detailsUrl") or ""))


def parse_snapshot(data: dict[str, Any]) -> Snapshot:
    payload = data.get("data") or {}
    pull_request = (payload.get("repository") or {}).get("pullRequest")

    if not pull_request:
        raise WatchError("the pull request was not found")

    commit = (nodes(pull_request, "commits") or [{}])[0].get("commit") or {}
    rollup = (commit.get("statusCheckRollup") or {}).get("contexts")
    threads = tuple(
        Thread(str(node.get("id")), bool(node.get("isResolved")), str(node.get("path") or ""), tuple(map(note, nodes(node, "comments"))))
        for node in nodes(pull_request, "reviewThreads")
    )

    return Snapshot(
        str((payload.get("viewer") or {}).get("login") or ""),
        str(pull_request.get("state") or ""),
        str(pull_request.get("mergeable") or ""),
        str(pull_request.get("headRefOid") or ""),
        str(pull_request.get("reviewDecision") or ""),
        tuple(check(node) for node in (rollup or {}).get("nodes") or []),
        tuple(map(note, nodes(pull_request, "comments"))),
        tuple(map(note, nodes(pull_request, "reviews"))),
        threads,
    )


def fetch(pull: Pull, clock: Clock) -> Snapshot:
    arguments = ["api", "graphql", "-f", "query=" + QUERY, "-f", "owner=" + pull.owner, "-f", "name=" + pull.name, "-F", f"number={pull.number}"]

    if pull.host != DEFAULT_HOST:
        arguments += ["--hostname", pull.host]

    try:
        return parse_snapshot(json.loads(run_gh(arguments, clock)))
    except ValueError as error:
        raise WatchError("gh api graphql printed no JSON") from error


def rate_limit_wait(body: str) -> float | None:
    match = RATE_LIMIT_WAIT.search(body)

    if not match or not RATE_LIMIT.search(body):
        return None

    parts = DURATION_PART.findall(match["span"])

    return float(sum(int(amount) * DURATION_UNITS[unit.lower()] for amount, unit in parts)) if parts else None


def workflow_of(name: str) -> str:
    job = name.rsplit(": ", 1)[-1]

    return job.split("/", 1)[0] if "/" in job else ""


def relevant_checks(checks: tuple[Check, ...], patterns: list[str]) -> tuple[list[Check], set[str]]:
    ignored = [item for item in checks if any(fnmatch.fnmatchcase(item.name.lower(), pattern.lower()) for pattern in patterns)]
    considered = [item for item in checks if item not in ignored]
    holds = {workflow_of(item.name) for item in checks if item.awaits_approval or (item.pending and item in ignored)}

    return considered, holds - {""}


def reviews_settled(snapshot: Snapshot) -> bool:
    open_threads = [thread for thread in snapshot.threads if not thread.resolved and any(map(snapshot.is_other, thread.comments))]

    return snapshot.decision != CHANGES_REQUESTED and not open_threads


def is_green(snapshot: Snapshot, considered: list[Check], holds: set[str]) -> bool:
    required = [item for item in considered if item.required] or considered
    passing = all(item.passed or (item.pending and (item.awaits_approval or item.name in holds)) for item in required)

    return bool(required) and passing and reviews_settled(snapshot)


def state_events(snapshot: Snapshot) -> list[str]:
    if snapshot.state != OPEN:
        return [snapshot.state.lower()]

    return ["merge conflict with the base branch"] if snapshot.mergeable == CONFLICTING else []


def feedback_events(baseline: Snapshot, current: Snapshot, absorbed: set[str]) -> list[str]:
    seen = {item.identifier for item in (*baseline.comments, *baseline.reviews)} | absorbed
    reviews = [item for item in current.reviews if item.identifier not in seen and item.state != PENDING_REVIEW and current.is_other(item)]
    comments = [item for item in current.comments if item.identifier not in seen and current.is_other(item)]

    return [f"review ({item.state.lower()}) by {item.author} {item.url}" for item in reviews] + [f"comment by {item.author} {item.url}" for item in comments]


def thread_events(baseline: Snapshot, current: Snapshot) -> list[str]:
    known = {thread.identifier: thread for thread in baseline.threads}
    seen = {item.identifier for thread in baseline.threads for item in thread.comments}
    lines = []

    for thread in current.threads:
        others = [item for item in thread.comments if current.is_other(item)]
        reopened = not thread.resolved and (thread.identifier not in known or known[thread.identifier].resolved)

        if reopened and others:
            lines.append(f"unresolved thread by {others[0].author} on {thread.path} {others[0].url}")
            continue

        lines += [f"review comment by {item.author} on {thread.path} {item.url}" for item in others if item.identifier not in seen]

    return lines


def pull_events(options: argparse.Namespace, baseline: Snapshot, current: Snapshot, absorbed: set[str]) -> list[str]:
    lines = state_events(current)

    if current.state != OPEN:
        return lines

    considered, holds = relevant_checks(current.checks, options.ignore)
    lines += [f"check failed: {item.name} ({item.outcome}) {item.url}".rstrip() for item in considered if item.failed]
    lines += feedback_events(baseline, current, absorbed) + thread_events(baseline, current)

    if options.until_green and not lines and is_green(current, considered, holds):
        lines.append(GREEN)

    return lines


def say(pull: Pull, text: str) -> None:
    print(f"{pull.label}: {text}", flush=True)


def request_path(pull: Pull) -> pathlib.Path:
    name = FILE_UNSAFE.sub("-", f"{pull.repository}-{pull.number}")

    return locations.state_directory(CONFIG_NAME) / (name + ".json")


def load_request(pull: Pull, head: str) -> Request:
    try:
        data = json.loads(request_path(pull).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Request(head)

    if not isinstance(data, dict) or data.get("head") != head:
        return Request(head)

    return Request(head, data.get("posted"), data.get("reposted"), data.get("reported"))


@contextlib.contextmanager
def request_lock(pull: Pull) -> Iterator[None]:
    path = request_path(pull).with_suffix(".lock")
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save_request(pull: Pull, request: Request) -> None:
    path = request_path(pull)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(dataclasses.asdict(request)), encoding="utf-8")
    os.replace(temporary, path)


class Reviewer:
    def __init__(self, trigger: str, clock: Clock) -> None:
        mention = MENTION.match(trigger)
        self.trigger = trigger
        self.login = mention["login"].lower() if mention else ""
        self.clock = clock
        self.announced: set[tuple[Pull, str, float]] = set()

    def is_reviewer(self, item: Note) -> bool:
        return item.author.lower() == self.login if self.login else item.is_bot

    def notices(self, snapshot: Snapshot) -> list[Note]:
        return [item for item in snapshot.comments if self.is_reviewer(item) and rate_limit_wait(item.body) is not None]

    def post(self, pull: Pull, request: Request, claim: str) -> None:
        if self.trigger not in review_trigger.triggers():
            raise WatchError(f"{self.trigger!r} is no longer a configured review trigger")

        setattr(request, claim, self.clock.now())
        save_request(pull, request)

        try:
            gh_once(["pr", "comment", str(pull.number), "-R", pull.repository, "--body", self.trigger])
        except GhRefused:
            setattr(request, claim, None)
            save_request(pull, request)
            raise

    def step(self, pull: Pull, snapshot: Snapshot) -> tuple[list[str], float | None]:
        with request_lock(pull):
            return self.locked_step(pull, snapshot)

    def locked_step(self, pull: Pull, snapshot: Snapshot) -> tuple[list[str], float | None]:
        request = load_request(pull, snapshot.head)

        if request.posted is None:
            if not any(self.is_reviewer(item) and item.commit == snapshot.head for item in snapshot.reviews):
                self.post(pull, request, "posted")
                say(pull, f"requested a review with {self.trigger} on {snapshot.head[:SHORT_SHA_LENGTH]}")

            return [], None

        since = (request.reposted or request.posted) - CLOCK_SKEW_SECONDS
        fresh = [item for item in self.notices(snapshot) if item.updated >= since]

        if not fresh:
            return [], None

        return self.after_rate_limit(pull, request, max(fresh, key=lambda item: item.updated))

    def after_rate_limit(self, pull: Pull, request: Request, notice: Note) -> tuple[list[str], float | None]:
        if request.reposted is not None:
            reported = request.reported is not None and notice.updated <= request.reported
            request.reported = notice.updated
            save_request(pull, request)

            return ([] if reported else [STILL_LIMITED]), None

        due = notice.updated + (rate_limit_wait(notice.body) or 0) + RATE_LIMIT_MARGIN_SECONDS
        now = self.clock.now()

        if now < due:
            if (pull, notice.identifier, notice.updated) not in self.announced:
                self.announced.add((pull, notice.identifier, notice.updated))
                say(pull, f"the reviewer is rate limited; requesting again in {math.ceil((due - now) / SECONDS_PER_MINUTE)}m")

            return [], due

        self.post(pull, request, "reposted")
        say(pull, "requested the review again after the rate limit")

        return [], None


def poll_events(options: argparse.Namespace, reviewer: Reviewer | None, baselines: dict[Pull, Snapshot], snapshots: dict[Pull, Snapshot]) -> tuple[list[str], list[float]]:
    lines: list[str] = []
    wake: list[float] = []

    for pull, snapshot in snapshots.items():
        absorbed: set[str] = set()

        if reviewer and snapshot.state == OPEN:
            found, due = reviewer.step(pull, snapshot)
            lines += [f"{pull.label}: {text}" for text in found]
            wake += [] if due is None else [due]
            absorbed = {item.identifier for item in reviewer.notices(snapshot)}

        lines += [f"{pull.label}: {text}" for text in pull_events(options, baselines[pull], snapshot, absorbed)]

    return lines, wake


def watch(options: argparse.Namespace, clock: Clock) -> int:
    deadline = clock.now() + options.timeout
    reviewer = Reviewer(options.trigger, clock) if options.request_review else None
    baselines: dict[Pull, Snapshot] = {}
    interval, previous = options.interval, None

    while True:
        snapshots = {pull: fetch(pull, clock) for pull in options.pulls}

        for pull, snapshot in snapshots.items():
            baselines.setdefault(pull, snapshot)

        lines, wake = poll_events(options, reviewer, baselines, snapshots)

        if lines:
            print(*lines, sep="\n", flush=True)
            return EVENT_STATUS

        now = clock.now()

        if now >= deadline:
            print(f"{PROGRAM}: no event within {spoken(options.timeout)}", file=sys.stderr)
            return TIMEOUT_STATUS

        current = list(snapshots.values())
        interval = options.interval if current != previous else min(interval * BACKOFF_FACTOR, options.max_interval)
        previous = current
        clock.sleep(min([interval, deadline - now, *(moment - now for moment in wake)]))


def main(arguments: list[str], clock: Clock | None = None) -> int:
    try:
        options = parse_options(arguments)
    except SystemExit as exit_request:
        return exit_request.code if isinstance(exit_request.code, int) else ERROR_STATUS

    try:
        return watch(options, clock or Clock())
    except WatchError as error:
        print(f"{PROGRAM}: {error}", file=sys.stderr)
        return ERROR_STATUS


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
