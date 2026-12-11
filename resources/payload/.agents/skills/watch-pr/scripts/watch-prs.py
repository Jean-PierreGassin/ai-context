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
import tempfile
import time
from collections.abc import Callable, Iterator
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
MINIMUM_INTERVAL_SECONDS = 10
BACKOFF_FACTOR = 1.5
RATE_LIMIT_MARGIN_SECONDS = 60
CLOCK_SKEW_SECONDS = 60
GH_ATTEMPTS = 3
GH_RETRY_SECONDS = 10
GH_TIMEOUT_SECONDS = 60
TRIGGER_ATTEMPTS = 2
PAGE_LIMIT = 50
SECONDS_PER_MINUTE = 60
SHORT_SHA_LENGTH = 7
DEFAULT_HOST = "github.com"
DEFAULT_STATE_KEY = "default"
STATE_KEY_VARIABLES = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID")
NOISE_PREFIX = "noise "
UNREVIEWED_PREFIX = "unreviewed "
SETTLE_PREFIX = "review-settle "
COOLDOWN_PREFIX = "review-cooldown "
BUDGET_PREFIX = "review-budget "
CHECKS_RUNNING, CHECKS_FAILED, CHECKS_DONE = "running", "failed", "done"
BUDGET_WINDOW_SECONDS = 3600
REVIEWING_LIMIT_SECONDS = 3600
LEDGER_NAME = "review-requests"
OPEN = "OPEN"
CONFLICTING = "CONFLICTING"
MERGEABLE = "MERGEABLE"
CHANGES_REQUESTED = "CHANGES_REQUESTED"
PENDING_REVIEW = "PENDING"
CANCELLED = "cancelled"
GREEN = "green: checks passed and reviews settled"
GREEN_DRAFT = GREEN + "; still a Draft, so ask the user whether to mark it Ready"
GREEN_MERGE_ALLOWED = GREEN + "; the repository is merge-allowed, so mark it Ready and merge it"
MERGE_ALLOWED_CONFIG = "merge-allowed"
NOTHING_LEFT = "nothing left to watch: every pull request is merged or closed"
STILL_LIMITED = "the reviewer is still rate limited after the review was requested again; not requesting again"
REVIEW_FINISHED = "{login} finished reviewing {head} with {count} finding{plural}: settle all of them, then push once"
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
WAIT_SPAN = r"(?P<span>\d+(?:\.\d+)?\s*[a-z]+(?:(?:\s*,\s*|\s+and\s+)\d+(?:\.\d+)?\s*[a-z]+)*)"
RATE_LIMIT_WAITS = (
    re.compile(r"please\s+wait\s+\**" + WAIT_SPAN + r"\**\s+before\s+requesting\s+another\s+review", re.IGNORECASE),
    re.compile(r"(?:next|more)\s+(?:included\s+)?reviews?\s+(?:will\s+be\s+)?available\s+in\s+(?:about\s+|approximately\s+)?" + WAIT_SPAN, re.IGNORECASE),
)
SKIPPED = re.compile(r"Review skipped", re.IGNORECASE)
DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)\s*(hour|hr|minute|min|second|sec)s?\b", re.IGNORECASE)
DURATION_UNITS = {"hour": 3600, "hr": 3600, "minute": 60, "min": 60, "second": 1, "sec": 1}
DEFAULT_NOISE = (
    r"auto-generated reply by coderabbit",
    r"auto-generated comment(?:: (?:summarize|rate limited))? by coderabbit",
    r"reached your codex usage limits",
    r"copilot was unable to review",
    r"you.ve used your [\d,]+ reviewed lines",
    r"^\[vc\]: #",
    r"is attempting to deploy a commit to .* on \[vercel\]",
)
REVIEWER_FINDINGS = re.compile(r"^#+\s*Actionable comments\b|Actionable comments posted:\s*[1-9]", re.IGNORECASE | re.MULTILINE)
REVIEW_FINDINGS = re.compile(r"Failed pre-merge checks", re.IGNORECASE)
REVIEWED_RANGE = re.compile(r"Reviewing files that changed from the base of the PR and between [0-9a-f]{40} and (?P<head>[0-9a-f]{40})\.")
NO_ACTIONABLE = re.compile(r"<!-- recent_review_status_start -->\s*No actionable comments were generated in the recent review\.\s*<!-- recent_review_status_end -->")
MENTION = re.compile(r"@(?P<login>[\w-]+)")
BOT_SUFFIX = "[bot]"
PAGE_INFO = "pageInfo { hasNextPage endCursor }"
CHECK_FIELDS = """
        __typename
        ... on CheckRun { databaseId name status conclusion detailsUrl isRequired(pullRequestNumber: $number) }
        ... on StatusContext { context state description targetUrl createdAt isRequired(pullRequestNumber: $number) }
"""
THREAD_FIELDS = "id isResolved path comments(last: 50) { totalCount nodes { id author { __typename login } createdAt updatedAt url commit: originalCommit { oid } } }"
RESOLVE_THREAD = "mutation($threadId: ID!) { resolveReviewThread(input: {threadId: $threadId}) { thread { id isResolved } } }"
REOPEN_THREAD = "mutation($threadId: ID!) { unresolveReviewThread(input: {threadId: $threadId}) { thread { id isResolved } } }"
QUERY = (
    """
query($owner: String!, $name: String!, $number: Int!) {
  viewer { login }
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      state isDraft mergeable headRefOid reviewDecision author { login }
      baseRef {
        branchProtectionRule { requiredStatusCheckContexts }
        rules(first: 50) { nodes { parameters { ... on RequiredStatusChecksParameters { requiredStatusChecks { context } } } } }
        target { ... on Commit { statusCheckRollup { state } } }
      }
      commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { """
    + PAGE_INFO
    + " nodes { "
    + CHECK_FIELDS
    + """ } } } } } }
      comments(last: 100) { nodes { id author { __typename login } createdAt updatedAt body url } }
      reviews(last: 100) { nodes { id author { __typename login } state body submittedAt url commit { oid } comments { totalCount } } }
      reviewThreads(first: 100) { """
    + PAGE_INFO
    + " nodes { "
    + THREAD_FIELDS
    + """ } }
    }
  }
}
"""
)
CHECKS_PAGE_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!, $after: String!) { repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
    " commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100, after: $after) { "
    + PAGE_INFO
    + " nodes { "
    + CHECK_FIELDS
    + " } } } } } } } } }"
)
THREADS_PAGE_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!, $after: String!) { repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
    " reviewThreads(first: 100, after: $after) { "
    + PAGE_INFO
    + " nodes { "
    + THREAD_FIELDS
    + " } } } } }"
)


class WatchError(Exception):
    pass


class GhRefused(WatchError):
    pass


class GhTimedOut(WatchError):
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
    key: str
    name: str
    pending: bool
    failed: bool
    passed: bool
    awaits_approval: bool
    required: bool
    outcome: str
    url: str

    @property
    def seen(self) -> str:
        return f"{self.key}={self.outcome}"


@dataclasses.dataclass(frozen=True)
class Note:
    identifier: str
    author: str
    is_bot: bool
    created: float
    updated: float
    body: str
    url: str
    state: str = ""
    commit: str = ""
    inline: int = 0

    @property
    def revision(self) -> str:
        return f"{self.identifier}@{self.updated:.0f}" if self.is_bot and self.updated > self.created else self.identifier

    @property
    def changed(self) -> float:
        return self.updated if self.is_bot else self.created


@dataclasses.dataclass(frozen=True)
class Thread:
    identifier: str
    resolved: bool
    path: str
    comments: tuple[Note, ...]
    total: int = 0


@dataclasses.dataclass(frozen=True)
class Snapshot:
    viewer: str
    state: str
    mergeable: str
    head: str
    decision: str
    expected: tuple[str, ...]
    checks: tuple[Check, ...]
    comments: tuple[Note, ...]
    reviews: tuple[Note, ...]
    threads: tuple[Thread, ...]
    is_draft: bool = False
    author: str = ""
    base_has_checks: bool = True

    def is_other(self, note: Note) -> bool:
        return note.is_bot or note.author != self.viewer

    @property
    def without_ci(self) -> bool:
        return not (self.checks or self.expected or self.base_has_checks)


@dataclasses.dataclass
class Baseline:
    taken_at: float = 0
    head: str = ""
    conflict_head: str = ""
    checks: set[str] = dataclasses.field(default_factory=set)
    comments: set[str] = dataclasses.field(default_factory=set)
    reviews: set[str] = dataclasses.field(default_factory=set)
    threads: dict[str, bool] = dataclasses.field(default_factory=dict)
    thread_comments: set[str] = dataclasses.field(default_factory=set)
    registered_head: str = ""
    registered_at: float | None = None
    green_head: str = ""
    ended: str = ""

    def is_new(self, item: Note, seen: set[str]) -> bool:
        return item.revision not in seen and item.changed >= self.taken_at - CLOCK_SKEW_SECONDS


@dataclasses.dataclass
class Request:
    head: str
    posted: float | None = None
    reposted: float | None = None
    reported: float | None = None
    seen: float = 0
    last: float | None = None
    skipped: float | None = None
    asked: str = ""
    done: float | None = None


@dataclasses.dataclass(frozen=True)
class Throttle:
    settle: float
    cooldown: float
    budget: int


@dataclasses.dataclass
class Outcome:
    lines: list[str] = dataclasses.field(default_factory=list)
    due: float | None = None
    waiting: bool = False
    reviewing: bool = False
    finished: str = ""
    settles: str = ""
    skipped: bool = False
    subject: str = ""
    hold: str = ""


def warn(text: str) -> None:
    print(f"{PROGRAM}: warning: {text}", file=sys.stderr, flush=True)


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
    lines = (line.strip() for line in locations.config_lines(name))

    return [line for line in lines if line and not line.startswith("#")]


def default_state_key() -> str:
    return next((os.environ[name] for name in STATE_KEY_VARIABLES if os.environ.get(name)), DEFAULT_STATE_KEY)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Exit at the first event on any watched pull request.")
    parser.add_argument("pulls", nargs="+", metavar="PR", help="owner/repo#N, a pull request URL, or N with -R")
    parser.add_argument("-R", "--repo", help="[HOST/]OWNER/REPO for pull requests given by number")
    parser.add_argument("--until-green", action="store_true", help="also exit once checks pass and reviews are settled")
    parser.add_argument("--ignore-check", action="append", default=[], metavar="GLOB", help="check names that never block or count")
    parser.add_argument("--request-review", action="store_true", help="post the review trigger once per head commit")
    parser.add_argument("--trigger", help="the review trigger to post; the first configured one by default")
    parser.add_argument("--reset", action="store_true", help="forget what earlier runs saw and start from the current state")
    parser.add_argument("--state-key", default=default_state_key(), help="whose baseline to keep (default: the agent session id)")
    parser.add_argument("--interval", type=duration, default=DEFAULT_INTERVAL, help="first poll interval, at least 10s (default 30s)")
    parser.add_argument("--max-interval", type=duration, default=DEFAULT_MAXIMUM_INTERVAL, help="longest poll interval (default 5m)")
    parser.add_argument("--timeout", type=duration, default=DEFAULT_TIMEOUT, help="give up after this long (default 2h)")

    return parser


def noise_patterns(configured: list[str]) -> list[re.Pattern[str]]:
    added = [line.removeprefix(NOISE_PREFIX).strip() for line in configured if line.startswith(NOISE_PREFIX)]

    return [re.compile(pattern, re.IGNORECASE | re.MULTILINE) for pattern in [*DEFAULT_NOISE, *added]]


def setting(configured: list[str], prefix: str, default: str) -> str:
    return next((line.removeprefix(prefix).strip() for line in reversed(configured) if line.startswith(prefix)), default)


def throttle(configured: list[str]) -> Throttle:
    default_settle, default_cooldown, default_budget = "15m", "1h", "3"
    budget = int(setting(configured, BUDGET_PREFIX, default_budget))
    settle = setting(configured, SETTLE_PREFIX, default_settle)
    cooldown = setting(configured, COOLDOWN_PREFIX, default_cooldown)

    if budget < 1:
        raise ValueError("review-budget must be at least 1")

    return Throttle(duration(settle), duration(cooldown), budget)


def parse_options(arguments: list[str]) -> argparse.Namespace:
    parser = build_parser()
    options = parser.parse_args(arguments)
    configured = config_lines(CONFIG_NAME)

    try:
        options.pulls = list(dict.fromkeys(parse_pull(text, options.repo) for text in options.pulls))
        options.noise = noise_patterns(configured)
    except (ValueError, re.error) as error:
        parser.error(str(error))

    options.unreviewed = {line.removeprefix(UNREVIEWED_PREFIX).strip().lower() for line in configured if line.startswith(UNREVIEWED_PREFIX)}
    setting_prefixes = (NOISE_PREFIX, UNREVIEWED_PREFIX, SETTLE_PREFIX, COOLDOWN_PREFIX, BUDGET_PREFIX)
    options.ignore = [*(line for line in configured if not line.startswith(setting_prefixes)), *options.ignore_check]

    try:
        options.throttle = throttle(configured)
    except (argparse.ArgumentTypeError, ValueError) as error:
        parser.error(f"the watch-pr settings file has a bad review setting: {error}")
    options.merge_allowed = {line.lower() for line in config_lines(MERGE_ALLOWED_CONFIG)}

    if options.interval < MINIMUM_INTERVAL_SECONDS:
        parser.error(f"--interval must be at least {MINIMUM_INTERVAL_SECONDS}s")

    if options.request_review:
        triggers = review_trigger.ordered_triggers()
        options.trigger = options.trigger or next(iter(triggers), "")

        if options.trigger not in triggers:
            parser.error(f"{options.trigger!r} is not a configured review trigger")

    return options


def gh_once(arguments: list[str]) -> str:
    command = "gh " + " ".join(arguments[:2])

    try:
        completed = subprocess.run(["gh", *arguments], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False, timeout=GH_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as failure:
        raise GhTimedOut(f"{command} did not answer within {GH_TIMEOUT_SECONDS}s") from failure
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


def pull_request_of(data: dict[str, Any]) -> dict[str, Any]:
    pull_request = ((data.get("data") or {}).get("repository") or {}).get("pullRequest")

    if not pull_request:
        raise WatchError("the pull request was not found")

    return pull_request


def contexts_of(pull_request: dict[str, Any]) -> dict[str, Any]:
    commit = (nodes(pull_request, "commits") or [{}])[0].get("commit") or {}

    return (commit.get("statusCheckRollup") or {}).get("contexts") or {}


def threads_of(pull_request: dict[str, Any]) -> dict[str, Any]:
    return pull_request.get("reviewThreads") or {}


def note(node: dict[str, Any]) -> Note:
    author = node.get("author") or {}
    login = str(author.get("login") or "ghost")
    is_bot = author.get("__typename") == "Bot" or login.endswith(BOT_SUFFIX)
    created = timestamp(node.get("createdAt") or node.get("submittedAt"))
    updated = timestamp(node.get("updatedAt") or node.get("submittedAt") or node.get("createdAt"))
    commit = str((node.get("commit") or {}).get("oid") or "")
    inline = int((node.get("comments") or {}).get("totalCount") or 0)
    body, url, state = str(node.get("body") or ""), str(node.get("url") or ""), str(node.get("state") or "")

    return Note(str(node.get("id")), login.removesuffix(BOT_SUFFIX), is_bot, created, updated, body, url, state, commit, inline)


def check(node: dict[str, Any]) -> Check:
    required = bool(node.get("isRequired"))

    if node.get("__typename") == "StatusContext":
        state, name, url = str(node.get("state") or ""), str(node.get("context")), str(node.get("targetUrl") or "")
        on_hold = state == "PENDING" and bool(APPROVAL_DESCRIPTION.search(str(node.get("description") or "")))
        key = "|".join(["status", name, url, str(node.get("createdAt") or "")])

        return Check(key, name, state in PENDING_STATES, state in FAILED_STATES, state == "SUCCESS", on_hold, required, state.lower(), url)

    status, conclusion = str(node.get("status") or ""), str(node.get("conclusion") or "")
    name, url = str(node.get("name")), str(node.get("detailsUrl") or "")
    key = "|".join(["run", str(node.get("databaseId") or ""), name, url])
    pending, failed, passed = status != "COMPLETED", conclusion in FAILED_CONCLUSIONS, conclusion in PASSED_CONCLUSIONS

    return Check(key, name, pending, failed, passed, status in APPROVAL_STATUSES, required, (conclusion or status).lower(), url)


def expected_checks(pull_request: dict[str, Any]) -> tuple[str, ...]:
    base = pull_request.get("baseRef") or {}
    protected = (base.get("branchProtectionRule") or {}).get("requiredStatusCheckContexts") or []
    ruled = [item.get("context") for rule in nodes(base, "rules") for item in ((rule.get("parameters") or {}).get("requiredStatusChecks") or [])]

    return tuple(sorted({str(name) for name in [*protected, *ruled] if name}))


def thread(node: dict[str, Any]) -> Thread:
    comments = tuple(map(note, nodes(node, "comments")))
    total = int((node.get("comments") or {}).get("totalCount") or 0)

    return Thread(str(node.get("id")), bool(node.get("isResolved")), str(node.get("path") or ""), comments, total)


def parse_snapshot(data: dict[str, Any], check_nodes: list[dict[str, Any]] | None = None, thread_nodes: list[dict[str, Any]] | None = None) -> Snapshot:
    pull_request = pull_request_of(data)
    check_nodes = (contexts_of(pull_request).get("nodes") or []) if check_nodes is None else check_nodes
    thread_nodes = (threads_of(pull_request).get("nodes") or []) if thread_nodes is None else thread_nodes

    return Snapshot(
        str(((data.get("data") or {}).get("viewer") or {}).get("login") or ""),
        str(pull_request.get("state") or ""),
        str(pull_request.get("mergeable") or ""),
        str(pull_request.get("headRefOid") or ""),
        str(pull_request.get("reviewDecision") or ""),
        expected_checks(pull_request),
        tuple(map(check, check_nodes)),
        tuple(map(note, nodes(pull_request, "comments"))),
        tuple(map(note, nodes(pull_request, "reviews"))),
        tuple(map(thread, thread_nodes)),
        bool(pull_request.get("isDraft")),
        str((pull_request.get("author") or {}).get("login") or ""),
        base_has_checks(pull_request),
    )


def base_has_checks(pull_request: dict[str, Any]) -> bool:
    base = pull_request.get("baseRef") or {}

    return "target" not in base or bool((base.get("target") or {}).get("statusCheckRollup"))


def host_arguments(pull: Pull) -> list[str]:
    return ["--hostname", pull.host] if pull.host != DEFAULT_HOST else []


def graphql(pull: Pull, clock: Clock, query: str, after: str = "") -> dict[str, Any]:
    arguments = ["api", "graphql", "-f", "query=" + query, "-f", "owner=" + pull.owner, "-f", "name=" + pull.name, "-F", f"number={pull.number}"]
    arguments += ["-f", "after=" + after] if after else []
    arguments += host_arguments(pull)

    try:
        data = json.loads(run_gh(arguments, clock))
    except ValueError as error:
        raise WatchError("gh api graphql printed no JSON") from error

    return data if isinstance(data, dict) else {}


def all_nodes(pull: Pull, clock: Clock, query: str, connection_of: Callable[[dict[str, Any]], dict[str, Any]], first: dict[str, Any]) -> list[dict[str, Any]]:
    collected = list(first.get("nodes") or [])
    info = first.get("pageInfo") or {}

    for _ in range(PAGE_LIMIT):
        if not info.get("hasNextPage"):
            break

        page = connection_of(pull_request_of(graphql(pull, clock, query, str(info.get("endCursor") or ""))))
        collected += page.get("nodes") or []
        info = page.get("pageInfo") or {}

    return collected


def fetch(pull: Pull, clock: Clock) -> Snapshot:
    data = graphql(pull, clock, QUERY)
    pull_request = pull_request_of(data)
    check_nodes = all_nodes(pull, clock, CHECKS_PAGE_QUERY, contexts_of, contexts_of(pull_request))
    thread_nodes = all_nodes(pull, clock, THREADS_PAGE_QUERY, threads_of, threads_of(pull_request))

    return parse_snapshot(data, check_nodes, thread_nodes)


def rate_limit_wait(body: str) -> float | None:
    match = next((found for pattern in RATE_LIMIT_WAITS if (found := pattern.search(body))), None)
    parts = DURATION_PART.findall(match["span"]) if match else []

    return float(sum(float(amount) * DURATION_UNITS[unit.lower()] for amount, unit in parts)) if parts else None


def has_findings(item: Note) -> bool:
    findings = REVIEWER_FINDINGS.search(item.body) or (item.state and REVIEW_FINDINGS.search(item.body))

    return bool(item.inline or item.state == CHANGES_REQUESTED or findings)


def is_noise(item: Note, patterns: list[re.Pattern[str]]) -> bool:
    if not item.is_bot or has_findings(item):
        return False

    return not item.body.strip() or any(pattern.search(item.body) for pattern in patterns)


def covers(item: Note, head: str) -> bool:
    return any(match["head"] == head for match in REVIEWED_RANGE.finditer(item.body))


def is_clean_review(item: Note, head: str) -> bool:
    reviewed = {match["head"] for match in REVIEWED_RANGE.finditer(item.body)}

    return item.is_bot and reviewed == {head} and bool(NO_ACTIONABLE.search(item.body)) and not has_findings(item)


def is_settled(thread: Thread, head: str, cleared: dict[str, float]) -> bool:
    if thread.resolved or not thread.comments or len(thread.comments) != thread.total:
        return False

    opener = thread.comments[0]
    by_one_bot = all(item.is_bot and item.author == opener.author for item in thread.comments)
    before_head = all(item.commit and item.commit != head for item in thread.comments)
    reviewed_after = opener.author in cleared and cleared[opener.author] >= max(item.updated for item in thread.comments)

    return by_one_bot and before_head and reviewed_after


def settled_threads(snapshot: Snapshot) -> list[Thread]:
    if snapshot.author != snapshot.viewer:
        return []

    flagged = {item.author for item in snapshot.reviews if item.is_bot and item.commit == snapshot.head and has_findings(item)}
    cleared = {item.author: item.updated for item in snapshot.comments if item.author not in flagged and is_clean_review(item, snapshot.head)}

    return [thread for thread in snapshot.threads if is_settled(thread, snapshot.head, cleared)]


def workflow_of(name: str) -> str:
    job = name.rsplit(": ", 1)[-1]

    return job.split("/", 1)[0] if "/" in job else ""


def relevant_checks(checks: tuple[Check, ...], patterns: list[str]) -> tuple[list[Check], set[str]]:
    ignored = [item for item in checks if any(fnmatch.fnmatchcase(item.name.lower(), pattern.lower()) for pattern in patterns)]
    considered = [item for item in checks if item not in ignored]
    holds = {workflow_of(item.name) for item in checks if item.awaits_approval or (item.pending and item in ignored)}

    return considered, holds - {""}


def conflict_head(snapshot: Snapshot, previous: Baseline | None) -> str:
    if snapshot.mergeable == CONFLICTING:
        return snapshot.head

    return "" if snapshot.mergeable == MERGEABLE or previous is None else previous.conflict_head


def observe(snapshot: Snapshot, previous: Baseline | None, now: float) -> Baseline:
    registered_at = None

    if snapshot.checks:
        kept = previous is not None and previous.registered_head == snapshot.head and previous.registered_at is not None
        registered_at = previous.registered_at if kept else now

    return Baseline(
        now,
        snapshot.head,
        conflict_head(snapshot, previous),
        {item.seen for item in snapshot.checks},
        {item.revision for item in snapshot.comments},
        {item.revision for item in snapshot.reviews},
        {thread.identifier: thread.resolved for thread in snapshot.threads},
        {item.revision for thread in snapshot.threads for item in thread.comments},
        snapshot.head,
        registered_at,
        previous.green_head if previous else "",
        previous.ended if previous else "",
    )


def fresh_baseline(snapshot: Snapshot, now: float) -> Baseline:
    return dataclasses.replace(observe(snapshot, None, now), conflict_head="", checks=set())


def open_threads(snapshot: Snapshot) -> list[Thread]:
    return [thread for thread in snapshot.threads if not thread.resolved and any(map(snapshot.is_other, thread.comments))]


def reviews_settled(snapshot: Snapshot) -> bool:
    return snapshot.decision != CHANGES_REQUESTED and not open_threads(snapshot)


def checks_registered(snapshot: Snapshot, upcoming: Baseline, now: float, interval: float) -> bool:
    if snapshot.without_ci:
        return True

    if snapshot.expected:
        return set(snapshot.expected) <= {item.name for item in snapshot.checks}

    return upcoming.registered_at is not None and now - upcoming.registered_at >= interval


def checks_pass(snapshot: Snapshot, considered: list[Check], holds: set[str]) -> bool:
    required = [item for item in considered if item.required] or considered
    passing = all(item.passed or (item.pending and (item.awaits_approval or item.name in holds)) for item in required)

    return (bool(required) or snapshot.without_ci) and passing


def is_green(snapshot: Snapshot, considered: list[Check], holds: set[str]) -> bool:
    return checks_pass(snapshot, considered, holds) and reviews_settled(snapshot)


def green_holds(snapshot: Snapshot, review: Outcome | None) -> list[str]:
    reasons = [review.hold] if review and review.waiting and review.hold else []
    reasons += ["a review that requested changes"] if snapshot.decision == CHANGES_REQUESTED else []

    for thread in open_threads(snapshot):
        first = next(item for item in thread.comments if snapshot.is_other(item))
        reasons.append(f"an unresolved thread by {first.author} on {thread.path} {first.url}")

    return [f"green is held by {reason}" for reason in reasons]


def state_events(baseline: Baseline, snapshot: Snapshot) -> list[str]:
    if snapshot.state != OPEN:
        return [snapshot.state.lower()]

    conflict = snapshot.mergeable == CONFLICTING and baseline.conflict_head != snapshot.head

    return ["merge conflict with the base branch"] if conflict else []


def check_events(baseline: Baseline, considered: list[Check]) -> list[str]:
    required = [item for item in considered if item.required] or considered
    changed = [item for item in considered if item.seen not in baseline.checks]
    failed = [f"check failed: {item.name} ({item.outcome}) {item.url}".rstrip() for item in changed if item.failed]
    cancelled = [f"check cancelled: {item.name} ({item.outcome}) {item.url}".rstrip() for item in changed if item.outcome == CANCELLED and item in required]

    return failed + cancelled


@dataclasses.dataclass(frozen=True)
class Feedback:
    item: Note
    line: str
    thread: str = ""


def feedback_events(baseline: Baseline, snapshot: Snapshot, absorbed: set[str], noise: list[re.Pattern[str]]) -> list[Feedback]:
    def is_feedback(item: Note, seen: set[str]) -> bool:
        return baseline.is_new(item, seen | absorbed) and snapshot.is_other(item) and not is_noise(item, noise)

    reviews = [item for item in snapshot.reviews if item.state != PENDING_REVIEW and is_feedback(item, baseline.reviews)]
    comments = [item for item in snapshot.comments if is_feedback(item, baseline.comments)]

    return [Feedback(item, f"review ({item.state.lower()}) by {item.author} {item.url}") for item in reviews] + [
        Feedback(item, f"comment by {item.author} {item.url}") for item in comments
    ]


def thread_events(baseline: Baseline, snapshot: Snapshot) -> list[Feedback]:
    found = []

    for thread in snapshot.threads:
        others = [item for item in thread.comments if snapshot.is_other(item)]
        fresh = [item for item in others if baseline.is_new(item, baseline.thread_comments)]
        known = thread.identifier in baseline.threads
        reopened = not thread.resolved and bool(others) and (baseline.threads[thread.identifier] if known else bool(fresh))

        if reopened:
            first = (fresh or others)[0]
            found.append(Feedback(first, f"unresolved thread by {first.author} on {thread.path} {first.url}", thread.identifier))
            continue

        found += [Feedback(item, f"review comment by {item.author} on {thread.path} {item.url}", thread.identifier) for item in fresh]

    return found


@dataclasses.dataclass
class Poll:
    baseline: Baseline
    snapshot: Snapshot
    upcoming: Baseline
    absorbed: set[str]
    now: float
    held: list[str] = dataclasses.field(default_factory=list)
    review: Outcome | None = None


def green_event(snapshot: Snapshot, merge_allowed: bool) -> str:
    if merge_allowed:
        return GREEN_MERGE_ALLOWED

    return GREEN_DRAFT if snapshot.is_draft else GREEN


def checks_state(snapshot: Snapshot, considered: list[Check], holds: set[str]) -> str:
    held = [item for item in considered if item.pending and (item.awaits_approval or item.name in holds)]
    running = any(item.pending and item not in held for item in considered) or not set(snapshot.expected) <= {item.name for item in snapshot.checks}

    if running:
        return CHECKS_RUNNING

    return CHECKS_DONE if all(item.passed or item in held for item in considered) else CHECKS_FAILED


def hold(poll: Poll, held: list[Feedback]) -> None:
    revisions = {found.item.revision for found in held}
    poll.upcoming.taken_at = poll.baseline.taken_at
    poll.upcoming.comments -= revisions
    poll.upcoming.reviews -= revisions
    poll.upcoming.thread_comments -= revisions

    for found in held:
        poll.upcoming.threads.pop(found.thread, None)


def review_lines(poll: Poll, feedback: list[Feedback], review: Outcome | None, reviewer: Reviewer | None) -> tuple[list[str], list[str]]:
    if review is None or reviewer is None:
        return [], [found.line for found in feedback]

    mine = [found for found in feedback if reviewer.is_reviewer(found.item)]
    others = [found.line for found in feedback if found not in mine]
    if review.reviewing and not review.finished:
        if mine:
            hold(poll, mine)

        return [], others

    if not review.finished:
        return [], [found.line for found in feedback]

    if not mine:
        return [f"{reviewer.login or 'the reviewer'} finished reviewing {review.finished[:SHORT_SHA_LENGTH]} with 0 findings"], others

    header = REVIEW_FINISHED.format(login=mine[0].item.author, head=review.finished[:SHORT_SHA_LENGTH], count=len(mine), plural="" if len(mine) == 1 else "s")

    return [header], [*(found.line for found in mine), *others]


def pull_events(options: argparse.Namespace, poll: Poll, merge_allowed: bool, review: Outcome | None = None, reviewer: Reviewer | None = None) -> list[str]:
    snapshot = poll.snapshot
    lines = state_events(poll.baseline, snapshot)

    if snapshot.state != OPEN:
        poll.upcoming.ended = snapshot.state
        return lines

    considered, holds = relevant_checks(snapshot.checks, options.ignore)
    lines += check_events(poll.baseline, considered)
    feedback = feedback_events(poll.baseline, snapshot, poll.absorbed, options.noise) + thread_events(poll.baseline, snapshot)
    header, body = review_lines(poll, feedback, review, reviewer)
    position = len(lines)
    lines += body

    if lines and review is not None and review.reviewing and reviewer is not None:
        lines.append(f"{reviewer.login or 'the reviewer'} is still reviewing {review.subject}: push nothing until its review is in")

    unreported = options.until_green and not lines and poll.baseline.green_head != snapshot.head
    settled = unreported and not (review and review.waiting) and checks_registered(snapshot, poll.upcoming, poll.now, options.interval)

    if settled and is_green(snapshot, considered, holds):
        poll.upcoming.green_head = snapshot.head
        lines.append(green_event(snapshot, merge_allowed))
    elif unreported and checks_pass(snapshot, considered, holds):
        poll.held = green_holds(snapshot, review)

    lines[position:position] = header

    return lines


def say(pull: Pull, text: str) -> None:
    print(f"{pull.label}: {text}", flush=True)


def state_path(pull: Pull, suffix: str) -> pathlib.Path:
    name = FILE_UNSAFE.sub("-", f"{pull.repository}-{pull.number}")

    return locations.state_directory(CONFIG_NAME) / (name + suffix)


def baseline_path(pull: Pull, key: str) -> pathlib.Path:
    return state_path(pull, "." + FILE_UNSAFE.sub("-", key) + ".baseline.json")


@contextlib.contextmanager
def locked(path: pathlib.Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.with_name(path.name + ".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def read_state(path: pathlib.Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

    return data if isinstance(data, dict) else {}


def write_state(path: pathlib.Path, data: dict[str, Any]) -> None:
    with locked(path):
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")

        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(data, sort_keys=True, default=sorted))

            os.replace(temporary, path)
        except OSError:
            pathlib.Path(temporary).unlink(missing_ok=True)
            raise


def load_baseline(pull: Pull, key: str) -> Baseline | None:
    data = read_state(baseline_path(pull, key))

    try:
        baseline = Baseline(**data) if data else None
    except TypeError:
        return None

    if baseline is not None:
        for name in ("checks", "comments", "reviews", "thread_comments"):
            setattr(baseline, name, set(getattr(baseline, name)))

    return baseline


def save_baselines(baselines: dict[Pull, Baseline], key: str) -> None:
    for pull, baseline in baselines.items():
        try:
            write_state(baseline_path(pull, key), dataclasses.asdict(baseline))
        except OSError as error:
            warn(f"could not save what {pull.label} looked like ({error}); a restart may report it again")


def load_request(pull: Pull, head: str, now: float) -> tuple[Request, bool]:
    data = read_state(state_path(pull, ".json"))
    last = data.get("last") or data.get("reposted") or data.get("posted")
    asked = data.get("asked") or (data.get("head") if last else "")
    done = data.get("done") if "asked" in data else last
    kept = {"last": last, "skipped": data.get("skipped"), "asked": asked, "done": done}

    if data.get("head") != head:
        return Request(head, seen=now, **kept), True

    seen = data.get("seen")

    return Request(head, data.get("posted"), data.get("reposted"), data.get("reported"), seen or now, **kept), seen is None


def ledger_path() -> pathlib.Path:
    return locations.state_directory(CONFIG_NAME) / (LEDGER_NAME + ".json")


def ledger_lock() -> contextlib.AbstractContextManager[None]:
    return locked(locations.state_directory(CONFIG_NAME) / LEDGER_NAME)


def spend(budget: int, now: float) -> float | None:
    path = ledger_path()

    with ledger_lock():
        data = read_state(path)
        posts = sorted(moment for moment in data.get("posts") or [] if moment > now - BUDGET_WINDOW_SECONDS)
        paused = float(data.get("paused") or 0)

        if paused > now:
            return paused

        if len(posts) >= budget:
            return posts[-budget] + BUDGET_WINDOW_SECONDS

        write_state(path, {"posts": [*posts, now], "paused": paused})

    return None


def refund(moment: float) -> None:
    path = ledger_path()

    with ledger_lock():
        data = read_state(path)
        kept = [item for item in data.get("posts") or [] if item != moment]
        write_state(path, {**data, "posts": kept})


def pause(until: float) -> None:
    path = ledger_path()

    with ledger_lock():
        data = read_state(path)
        paused = float(data.get("paused") or 0)

        if until > paused:
            write_state(path, {**data, "paused": until})


def save_request(pull: Pull, request: Request) -> None:
    try:
        write_state(state_path(pull, ".json"), dataclasses.asdict(request))
    except OSError as error:
        raise WatchError(f"could not record the review request for {pull.label}: {error}") from error


class Reviewer:
    def __init__(self, trigger: str, clock: Clock, throttle: Throttle) -> None:
        mention = MENTION.match(trigger)
        self.trigger = trigger
        self.login = mention["login"].lower() if mention else ""
        self.clock = clock
        self.throttle = throttle
        self.announced: set[tuple[Pull, str, float]] = set()

    def is_reviewer(self, item: Note) -> bool:
        return item.author.lower() == self.login if self.login else item.is_bot

    def notices(self, snapshot: Snapshot) -> list[Note]:
        return [item for item in snapshot.comments if self.is_reviewer(item) and rate_limit_wait(item.body) is not None]

    def observe_limits(self, snapshot: Snapshot) -> None:
        now = self.clock.now()
        dues = [item.updated + (rate_limit_wait(item.body) or 0) + RATE_LIMIT_MARGIN_SECONDS for item in self.notices(snapshot)]

        if any(due > now for due in dues):
            pause(max(dues))

    def answers(self, snapshot: Snapshot, since: float, asked: str) -> list[Note]:
        answer = re.compile(r"\b(?:Full\s+)?Review finished\.|Action not completed|Review skipped", re.IGNORECASE)
        changed = [item for item in snapshot.comments if self.is_reviewer(item) and item.updated >= since - CLOCK_SKEW_SECONDS]
        replies = [item for item in changed if item.created >= since - CLOCK_SKEW_SECONDS]
        final = [item for item in changed if (item in replies and answer.search(item.body)) or rate_limit_wait(item.body) is not None or covers(item, asked)]
        acknowledged = bool(replies)
        reviews = [item for item in snapshot.reviews if self.is_reviewer(item) and item.commit == asked and item.updated >= since - CLOCK_SKEW_SECONDS]

        return final + ([] if acknowledged else reviews)

    def landed(self, pull: Pull, since: float) -> bool:
        snapshot = fetch(pull, self.clock)
        mine = [item for item in snapshot.comments if not item.is_bot and item.author == snapshot.viewer]

        return any(item.body.strip() == self.trigger and item.created >= since - CLOCK_SKEW_SECONDS for item in mine)

    def release(self, pull: Pull, request: Request, before: Request) -> None:
        for field in dataclasses.fields(Request):
            setattr(request, field.name, getattr(before, field.name))

        save_request(pull, request)

    def timed_out(self, pull: Pull, request: Request, claimed_at: float, before: Request) -> bool:
        try:
            landed = self.landed(pull, claimed_at)
        except WatchError as error:
            self.release(pull, request, before)
            warn(f"{pull.label}: could not check whether the review request landed ({error}); the next run requests it again")
            raise

        if not landed:
            self.release(pull, request, before)

        return landed

    def post(self, pull: Pull, request: Request, claim: str) -> None:
        if self.trigger not in review_trigger.triggers():
            raise WatchError(f"{self.trigger!r} is no longer a configured review trigger")

        before = dataclasses.replace(request)

        for attempt in range(1, TRIGGER_ATTEMPTS + 1):
            claimed_at = self.clock.now()
            setattr(request, claim, claimed_at)
            request.last, request.asked, request.done = claimed_at, request.head, None
            save_request(pull, request)

            try:
                gh_once(["pr", "comment", str(pull.number), "-R", pull.repository, "--body", self.trigger])
                return
            except GhRefused:
                self.release(pull, request, before)
                raise
            except GhTimedOut:
                if self.timed_out(pull, request, claimed_at, before):
                    return

                if attempt == TRIGGER_ATTEMPTS:
                    raise

    def spend_and_post(self, pull: Pull, request: Request, claim: str) -> float | None:
        now = self.clock.now()
        due = spend(self.throttle.budget, now)

        if due is not None:
            return due

        try:
            self.post(pull, request, claim)
        except WatchError:
            refund(now)
            raise

        return None

    def step(self, pull: Pull, snapshot: Snapshot, checks: str) -> Outcome:
        with locked(state_path(pull, ".request")):
            return self.locked_step(pull, snapshot, checks)

    def locked_step(self, pull: Pull, snapshot: Snapshot, checks: str) -> Outcome:
        now = self.clock.now()
        request, changed = load_request(pull, snapshot.head, now)

        if changed:
            save_request(pull, request)

        outstanding = request.last is not None and request.done is None
        answers = self.answers(snapshot, request.last, request.asked) if outstanding else []
        completions = [item for item in answers if rate_limit_wait(item.body) is None and not SKIPPED.search(item.body)]
        skips = [item for item in answers if SKIPPED.search(item.body)]
        asked = request.asked[:SHORT_SHA_LENGTH]

        if outstanding and not answers and now < request.last + REVIEWING_LIMIT_SECONDS:
            return Outcome(due=request.last + REVIEWING_LIMIT_SECONDS, waiting=True, reviewing=True, subject=asked, hold=f"the requested review of {asked}, still in progress")

        if outstanding and not answers:
            request.done = now
            save_request(pull, request)

        if skips:
            return Outcome([f"the reviewer skipped the review ({skips[-1].url}); not requesting it again on this pull request"], settles=request.asked, skipped=True)

        if request.skipped is not None:
            return Outcome()

        finished = request.asked if completions else ""

        if completions and request.asked == snapshot.head:
            return Outcome(finished=finished, settles=finished)

        outcome = self.request_head(pull, snapshot, checks, request)

        return dataclasses.replace(outcome, finished=finished, settles=finished)

    def settle(self, pull: Pull, review: Outcome) -> None:
        path = state_path(pull, ".json")
        now = self.clock.now()

        with locked(state_path(pull, ".request")):
            data = read_state(path)

            if data.get("asked") == review.settles and data.get("done") is None:
                write_state(path, {**data, "done": now, "skipped": now if review.skipped else data.get("skipped")})

    def request_head(self, pull: Pull, snapshot: Snapshot, checks: str, request: Request) -> Outcome:
        now = self.clock.now()
        head = snapshot.head[:SHORT_SHA_LENGTH]

        if request.posted is not None:
            return self.after_post(pull, request, snapshot)

        reviewed = [item for item in snapshot.reviews if self.is_reviewer(item) and item.commit == snapshot.head]

        if reviewed or any(self.is_reviewer(item) and covers(item, snapshot.head) for item in snapshot.comments):
            return Outcome()

        if checks != CHECKS_DONE:
            return Outcome(waiting=checks == CHECKS_RUNNING, hold=f"a review of {head} not requested yet: its checks are still running")

        settled = request.seen + self.throttle.settle
        cooled = (request.last or 0) + self.throttle.cooldown

        if now < settled:
            return Outcome(due=max(settled, cooled), waiting=True, hold=f"a review of {head} not requested yet: the branch is still settling")

        if now < cooled:
            return Outcome(due=cooled, waiting=True, hold=f"a review of {head} not requested yet: the last request on this pull request is under {spoken(self.throttle.cooldown)} old")

        due = self.spend_and_post(pull, request, "posted")

        if due is not None:
            return Outcome(due=due, waiting=True, hold=f"a review of {head} not requested yet: the hourly review budget is spent or paused by a rate limit")

        say(pull, f"requested a review with {self.trigger} on {head}")

        return Outcome(waiting=True, reviewing=True, subject=head, hold=f"the requested review of {head}, still in progress")

    def after_post(self, pull: Pull, request: Request, snapshot: Snapshot) -> Outcome:
        since = (request.reposted or request.posted) - CLOCK_SKEW_SECONDS
        fresh = [item for item in self.notices(snapshot) if item.updated >= since]

        if not fresh:
            return Outcome()

        return self.after_rate_limit(pull, request, max(fresh, key=lambda item: item.updated))

    def after_rate_limit(self, pull: Pull, request: Request, notice: Note) -> Outcome:
        if request.reposted is not None:
            reported = request.reported is not None and notice.updated <= request.reported
            request.reported = notice.updated
            save_request(pull, request)

            return Outcome([] if reported else [STILL_LIMITED])

        due = notice.updated + (rate_limit_wait(notice.body) or 0) + RATE_LIMIT_MARGIN_SECONDS
        now = self.clock.now()
        head = request.head[:SHORT_SHA_LENGTH]

        if now < due:
            if (pull, notice.identifier, notice.updated) not in self.announced:
                self.announced.add((pull, notice.identifier, notice.updated))
                say(pull, f"the reviewer is rate limited; requesting again in {math.ceil((due - now) / SECONDS_PER_MINUTE)}m")

            return Outcome(due=due, waiting=True, hold=f"a review of {head} not requested again yet: the reviewer is rate limited")

        later = self.spend_and_post(pull, request, "reposted")

        if later is not None:
            return Outcome(due=later, waiting=True, hold=f"a review of {head} not requested again yet: the hourly review budget is spent or paused by a rate limit")

        say(pull, "requested the review again after the rate limit")

        return Outcome(waiting=True, reviewing=True, subject=head, hold=f"the requested review of {head}, still in progress")


def change_thread(pull: Pull, mutation: str, identifier: str, clock: Clock) -> None:
    run_gh(["api", "graphql", "-f", "query=" + mutation, "-f", "threadId=" + identifier, *host_arguments(pull)], clock)


def comment_ids(thread: Thread) -> tuple[str, ...]:
    return tuple(item.identifier for item in thread.comments)


def reopen_changed_threads(pull: Pull, settled: list[Thread], clock: Clock) -> tuple[Snapshot, set[str]]:
    judged = {item.identifier: comment_ids(item) for item in settled}
    live = fetch(pull, clock)
    changed = [item for item in live.threads if item.identifier in judged and comment_ids(item) != judged[item.identifier]]

    for item in changed:
        change_thread(pull, REOPEN_THREAD, item.identifier, clock)
        say(pull, f"reopened the thread on {item.path}: a comment arrived while it was being resolved")

    reopened = tuple(dataclasses.replace(item, resolved=False) if item in changed else item for item in live.threads)

    return dataclasses.replace(live, threads=reopened), set(judged) - {item.identifier for item in changed}


def resolve_settled_threads(pull: Pull, poll: Poll, clock: Clock) -> None:
    settled = settled_threads(poll.snapshot)
    head = poll.snapshot.head[:SHORT_SHA_LENGTH]

    if not settled:
        return

    for item in settled:
        change_thread(pull, RESOLVE_THREAD, item.identifier, clock)
        opener = item.comments[0]
        say(pull, f"resolved {opener.author}'s thread on {item.path}: it reviewed {head} with no actionable comments {opener.url}")

    live, resolved = reopen_changed_threads(pull, settled, clock)
    poll.upcoming = dataclasses.replace(observe(live, poll.baseline, poll.now), taken_at=poll.upcoming.taken_at)
    poll.snapshot = dataclasses.replace(live, threads=tuple(item for item in live.threads if item.identifier not in resolved))


def poll_events(options: argparse.Namespace, reviewer: Reviewer | None, polls: dict[Pull, Poll], clock: Clock) -> tuple[list[str], list[float]]:
    lines: list[str] = []
    wake: list[float] = []

    for pull, poll in polls.items():
        if poll.snapshot.state == OPEN:
            resolve_settled_threads(pull, poll, clock)

        reviewed = f"{pull.owner}/{pull.name}".lower() not in options.unreviewed
        review = None

        if reviewer and poll.snapshot.state == OPEN and poll.snapshot.author == poll.snapshot.viewer:
            reviewer.observe_limits(poll.snapshot)

        if reviewer and reviewed and poll.snapshot.state == OPEN and poll.snapshot.is_draft:
            considered, holds = relevant_checks(poll.snapshot.checks, options.ignore)
            review = reviewer.step(pull, poll.snapshot, checks_state(poll.snapshot, considered, holds))
            lines += [f"{pull.label}: {text}" for text in review.lines]
            wake += [] if review.due is None else [review.due]
            poll.review = review
            poll.absorbed = {item.revision for item in reviewer.notices(poll.snapshot)}

        merge_allowed = f"{pull.owner}/{pull.name}".lower() in options.merge_allowed
        lines += [f"{pull.label}: {text}" for text in pull_events(options, poll, merge_allowed, review, reviewer)]

    return lines, wake


def take_polls(options: argparse.Namespace, baselines: dict[Pull, Baseline | None], clock: Clock) -> dict[Pull, Poll]:
    started, snapshots = {}, {}

    for pull in baselines:
        started[pull] = clock.now()
        snapshots[pull] = fetch(pull, clock)

    now = clock.now()
    polls = {}

    for pull, snapshot in snapshots.items():
        baseline = baselines[pull] or fresh_baseline(snapshot, started[pull])
        upcoming = dataclasses.replace(observe(snapshot, baseline, now), taken_at=started[pull])
        polls[pull] = Poll(baseline, snapshot, upcoming, set(), now)

    fresh = {pull: poll.baseline for pull, poll in polls.items() if baselines[pull] is None}

    if fresh:
        save_baselines(fresh, options.state_key)

    return polls


def starting_baselines(options: argparse.Namespace) -> dict[Pull, Baseline | None]:
    loaded = {pull: None if options.reset else load_baseline(pull, options.state_key) for pull in options.pulls}

    return {pull: baseline for pull, baseline in loaded.items() if baseline is None or not baseline.ended}


def watch(options: argparse.Namespace, clock: Clock) -> int:
    deadline = clock.now() + options.timeout
    reviewer = Reviewer(options.trigger, clock, options.throttle) if options.request_review else None
    baselines = starting_baselines(options)
    interval, previous = options.interval, None

    if not baselines:
        print(NOTHING_LEFT, flush=True)
        return EVENT_STATUS

    while True:
        polls = take_polls(options, baselines, clock)
        lines, wake = poll_events(options, reviewer, polls, clock)
        upcoming = {pull: poll.upcoming for pull, poll in polls.items()}
        baselines.update(upcoming)

        if lines:
            print(*lines, sep="\n", flush=True)

        for pull, poll in polls.items():
            if reviewer and poll.review and poll.review.settles:
                reviewer.settle(pull, poll.review)

        save_baselines(upcoming, options.state_key)

        if lines:
            return EVENT_STATUS

        now = clock.now()

        if now >= deadline:
            held = [f"{pull.label}: {text}" for pull, poll in polls.items() for text in poll.held]

            if held:
                print(*held, sep="\n", file=sys.stderr)

            print(f"{PROGRAM}: no event within {spoken(options.timeout)}", file=sys.stderr)
            return TIMEOUT_STATUS

        current = [poll.snapshot for poll in polls.values()]
        interval = options.interval if current != previous else min(interval * BACKOFF_FACTOR, options.max_interval)
        previous = current
        clock.sleep(min([interval, deadline - now, *(moment - now for moment in wake)]))


def main(arguments: list[str], clock: Clock | None = None) -> int:
    try:
        return watch(parse_options(arguments), clock or Clock())
    except SystemExit as exit_request:
        return exit_request.code if isinstance(exit_request.code, int) else ERROR_STATUS
    except (WatchError, OSError) as error:
        print(f"{PROGRAM}: {error}", file=sys.stderr)
        return ERROR_STATUS


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
