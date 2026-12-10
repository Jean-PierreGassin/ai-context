from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

from agent_hooks import event, gh, locations, release_gate, repository, session_name
from agent_hooks.state import JsonStore

HOOK_NAME = "ticket-state"
TITLE_KEY = re.compile("(" + session_name.TICKET_KEY.pattern + r")\s*[-:]\s")
PULL_REQUEST_REPOSITORY = re.compile(r"github\.com/([^/]+/[^/]+)/pull/")
RELEASED = re.compile(r"Released (\S+) ([0-9a-f]{7,40}): [^\n\"]*? succeeded\.")
LINKED_PULL_REQUEST = re.compile(r"pullrequest=\{[^}]*stateCount=[1-9]")
MISSING_TICKET = "does not exist"
DEVELOPMENT_FIELD = "customfield_10000"
ACLI_TIMEOUT_SECONDS = 6
MAXIMUM_TICKETS = 2
TO_DO, IN_PROGRESS, IN_REVIEW, DONE = "To Do", "In Progress", "In Review", "Done"
ORDER = (TO_DO, IN_PROGRESS, IN_REVIEW, DONE)
DEPLOYS_ON_MERGE = "auto"


@dataclass(frozen=True)
class PullRequest:
    title: str
    state: str
    is_draft: bool
    url: str
    author: str
    merge_commit: str

    @property
    def repository(self) -> str:
        found = PULL_REQUEST_REPOSITORY.search(self.url)

        return found.group(1) if found else ""


@dataclass(frozen=True)
class Work:
    key: str
    pull_request: PullRequest | None


@dataclass(frozen=True)
class Expectation:
    status: str
    reason: str
    asks_link: bool = False
    awaits_release: bool = False
    assigns: bool = False


@dataclass(frozen=True)
class Ticket:
    status: str
    assignee: str
    linked: bool | None
    exists: bool = True


def configured(name: str) -> str:
    for line in locations.config_lines(HOOK_NAME):
        words = line.split(None, 1)

        if len(words) == 2 and words[0] == name:
            return os.path.expanduser(words[1].strip())

    return ""


def acli_path() -> str:
    found = shutil.which("acli") or ""
    fallback = configured("acli")

    return found or (fallback if fallback and os.access(fallback, os.X_OK) else "")


def acli(path: str, arguments: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            [path, *arguments],
            capture_output=True,
            text=True,
            timeout=ACLI_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def pull_request(root: str) -> PullRequest | None:
    try:
        found = json.loads(gh.output(["pr", "view", "--json", "title,state,isDraft,url,author,mergeCommit"], root) or "null")
    except ValueError:
        return None

    if not isinstance(found, dict) or not found.get("url"):
        return None

    author = (found.get("author") or {}).get("login") or ""
    merge_commit = (found.get("mergeCommit") or {}).get("oid") or ""

    return PullRequest(str(found.get("title") or ""), str(found.get("state") or ""), bool(found.get("isDraft")), str(found["url"]), str(author), str(merge_commit))


def session_key(hook_event: dict[str, Any]) -> str:
    name = session_name.store(event.session_name(hook_event)).load().get("name")
    found = session_name.TICKET_KEY.match(name) if isinstance(name, str) else None

    return found.group(0) if found else ""


def ticket_key(branch: str, opened: PullRequest | None, named: str) -> str:
    branch_key = session_name.TICKET_KEY.search(branch)
    title_key = TITLE_KEY.match(opened.title) if opened else None

    if branch_key:
        return branch_key.group(0)

    return title_key.group(1) if title_key else named


def work_items(hook_event: dict[str, Any], edited: dict[str, Any]) -> list[Work]:
    roots = list(dict.fromkeys(root for listed in edited.values() if isinstance(listed, list) for root in listed if isinstance(root, str)))
    named = session_key(hook_event)
    found: dict[str, Work] = {}

    for root in roots:
        branch = repository.git(root, "symbolic-ref", "--quiet", "--short", "HEAD") if os.path.isdir(root) else ""
        opened = pull_request(root) if branch else None
        key = ticket_key(branch, opened, named)

        if key and (key not in found or (opened and not found[key].pull_request)):
            found[key] = Work(key, opened)

    return list(found.values())[:MAXIMUM_TICKETS]


def released(hook_event: dict[str, Any], opened: PullRequest) -> bool:
    try:
        text = pathlib.Path(str(hook_event.get("transcript_path") or "")).read_text(errors="replace")
    except OSError:
        return False

    lines = RELEASED.findall(text)

    return bool(opened.merge_commit) and any(name.casefold() == opened.repository.casefold() and opened.merge_commit.startswith(short) for name, short in lines)


def is_mine(opened: PullRequest | None) -> bool:
    if not opened or not opened.author:
        return True

    store = JsonStore(HOOK_NAME, "user")
    login = store.load().get("login")

    if not isinstance(login, str) or not login:
        login = (gh.output(["api", "user", "--jq", ".login"]) or "").strip()

        if login:
            store.merge({"login": login})

    return bool(login) and login.casefold() == opened.author.casefold()


def expectation(hook_event: dict[str, Any], work: Work) -> Expectation:
    opened = work.pull_request

    if not opened or opened.state == "CLOSED":
        return Expectation(IN_PROGRESS, "you are working on it", assigns=True)

    if opened.state == "MERGED":
        line = release_gate.release_line(opened.repository)

        if line and line[0] == DEPLOYS_ON_MERGE:
            return Expectation(DONE, "its PR is merged and merging deploys it")

        if released(hook_event, opened):
            return Expectation(DONE, "its production release succeeded")

        return Expectation(IN_REVIEW, "its PR is merged", awaits_release=True)

    if opened.is_draft:
        return Expectation(IN_PROGRESS, "its PR is a Draft", assigns=is_mine(opened))

    return Expectation(IN_REVIEW, "its PR is Ready", asks_link=True)


def ticket(path: str, key: str) -> Ticket | None:
    completed = acli(path, ["jira", "workitem", "view", key, "--fields", "status,assignee," + DEVELOPMENT_FIELD, "--json"])

    if completed is not None and completed.returncode != 0 and MISSING_TICKET in completed.stdout + completed.stderr:
        return Ticket("", "", None, exists=False)

    try:
        found = json.loads(completed.stdout if completed is not None and completed.returncode == 0 else "")
        fields = found["fields"]
        status = fields["status"]
    except (ValueError, KeyError, TypeError):
        return None

    category = str((status.get("statusCategory") or {}).get("key") or "")
    name = str(status.get("name") or "")
    assignee = fields.get("assignee") or {}
    development = fields.get(DEVELOPMENT_FIELD)
    linked = bool(LINKED_PULL_REQUEST.search(str(development or ""))) if DEVELOPMENT_FIELD in fields else None

    if category == "new":
        name = TO_DO
    elif category == "done":
        name = DONE
    elif name not in ORDER:
        name = IN_PROGRESS

    return Ticket(name, str(assignee.get("emailAddress") or assignee.get("displayName") or ""), linked)


def current_user(path: str) -> str:
    store = JsonStore(HOOK_NAME, "user")
    remembered = store.load().get("email")

    if isinstance(remembered, str) and remembered:
        return remembered

    completed = acli(path, ["jira", "auth", "status"])
    found = re.search(r"Email:\s*(\S+)", completed.stdout) if completed is not None and completed.returncode == 0 else None
    email = found.group(1) if found else ""

    if email:
        store.merge({"email": email})

    return email


def described(work: Work, expected: Expectation) -> str:
    pull_request_part = " (" + work.pull_request.url + ")" if work.pull_request else ""

    return "This is ticket work on " + work.key + pull_request_part + ", and " + expected.reason + "."


def wanted(expected: Expectation, work: Work) -> str:
    assigned = " and assigned to you" if expected.assigns else ""
    link = ", with " + work.pull_request.url + " linked to it" if expected.asks_link and work.pull_request else ""

    return "it should be " + expected.status + assigned + link


def command_name(path: str) -> str:
    return "acli" if not path or shutil.which("acli") == path else shlex.quote(path)


def transition(cli: str, key: str, status: str) -> str:
    return "`" + cli + " jira workitem transition --key " + key + ' --status "' + status + '" --yes`'


def needs_link(work: Work, expected: Expectation, found: Ticket) -> bool:
    return expected.asks_link and work.pull_request is not None and found.linked is False


def instructions(cli: str, work: Work, expected: Expectation, found: Ticket, me: str) -> list[str]:
    steps = []

    if ORDER.index(found.status) < ORDER.index(expected.status):
        steps.append(transition(cli, work.key, expected.status))

    if expected.assigns and (not found.assignee or (me and found.assignee.casefold() != me.casefold())):
        steps.append("`" + cli + " jira workitem assign --key " + work.key + " --assignee @me --yes`")

    if needs_link(work, expected, found) and work.pull_request:
        steps.append("`tix jira link` on the branch of " + work.pull_request.url)

    return steps


def lag_report(cli: str, work: Work, expected: Expectation, found: Ticket, me: str) -> str:
    steps = instructions(cli, work, expected, found, me)
    release = " Once its production release succeeds, move it to Done with " + transition(cli, work.key, DONE) + "." if expected.awaits_release else ""

    if not steps:
        return ""

    owner = "assigned to " + found.assignee if found.assignee else "unassigned"
    unlinked = ", with no PR linked" if needs_link(work, expected, found) else ""

    return (
        described(work, expected)
        + " Jira shows it "
        + found.status
        + ", "
        + owner
        + unlinked
        + ", but "
        + wanted(expected, work)
        + ". Run "
        + " and ".join(steps)
        + "."
        + release
        + " Then say in your reply what you moved."
    )


def unread_report(cli: str, work: Work, expected: Expectation, reason: str) -> str:
    release = " Has it reached production? If so, it should be Done." if expected.awaits_release else ""

    return (
        described(work, expected)
        + " So "
        + wanted(expected, work)
        + ", but I could not read the ticket to check ("
        + reason
        + ")."
        + release
        + " Check it, move it if it lags ("
        + transition(cli, work.key, expected.status)
        + "), and say in your reply where it stands."
    )


def awaiting_release_report(cli: str, work: Work, expected: Expectation, found: Ticket) -> str:
    if not expected.awaits_release or found.status == DONE:
        return ""

    return (
        described(work, expected)
        + " Jira shows it "
        + found.status
        + ". Has it reached production? If so, move it to Done with "
        + transition(cli, work.key, DONE)
        + "; if not, say in your reply that it waits on the release."
    )


def work_report(hook_event: dict[str, Any], path: str, work: Work) -> tuple[str, str]:
    cli = command_name(path)

    if not path:
        expected = expectation(hook_event, work)
        return unread_report(cli, work, expected, "acli is not installed"), "unread-" + expected.status

    found = ticket(path, work.key)

    if found and not found.exists:
        return "", "missing"

    expected = expectation(hook_event, work)

    if not found:
        return unread_report(cli, work, expected, "acli could not read it"), "unread-" + expected.status

    me = current_user(path)
    report = lag_report(cli, work, expected, found, me) or awaiting_release_report(cli, work, expected, found)

    return report, "-".join((expected.status, found.status, found.assignee, str(found.linked)))


def reports(hook_event: dict[str, Any], edited: dict[str, Any]) -> list[str]:
    if hook_event.get("agent_id"):
        return []

    works = work_items(hook_event, edited)

    if not works:
        return []

    path = acli_path()
    store = JsonStore(HOOK_NAME, event.session_name(hook_event))
    reported = store.load().get("reported", [])
    found = []

    for work in works:
        report, signature = work_report(hook_event, path, work)
        marker = work.key + ":" + signature

        if report and marker not in reported:
            found.append(report)
            reported.append(marker)

    if found:
        store.merge({"reported": reported})

    return found
