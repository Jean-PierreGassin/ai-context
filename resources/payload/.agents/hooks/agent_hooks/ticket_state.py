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

from agent_hooks import event, locations, repository
from agent_hooks.state import JsonStore

HOOK_NAME = "ticket-state"
TICKET_KEY = re.compile(r"\b[A-Z][A-Z0-9]+-[0-9]+\b")
PULL_REQUEST_REPOSITORY = re.compile(r"github\.com/([^/]+/[^/]+)/pull/")
GH_TIMEOUT_SECONDS = 4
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


@dataclass(frozen=True)
class Ticket:
    status: str
    assignee: str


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


def run(arguments: list[str], directory: str, timeout: int) -> str:
    try:
        completed = subprocess.run(
            arguments,
            cwd=directory or None,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""

    return completed.stdout if completed.returncode == 0 else ""


def pull_request(root: str) -> PullRequest | None:
    if not shutil.which("gh"):
        return None

    try:
        found = json.loads(run(["gh", "pr", "view", "--json", "title,state,isDraft,url"], root, GH_TIMEOUT_SECONDS))
    except ValueError:
        return None

    if not isinstance(found, dict) or not found.get("url"):
        return None

    return PullRequest(str(found.get("title") or ""), str(found.get("state") or ""), bool(found.get("isDraft")), str(found["url"]))


def session_key(hook_event: dict[str, Any]) -> str:
    name = JsonStore("session-name", event.session_name(hook_event)).load().get("name")
    found = TICKET_KEY.match(name) if isinstance(name, str) else None

    return found.group(0) if found else ""


def edited_roots(hook_event: dict[str, Any]) -> list[str]:
    stored = JsonStore("verify-changes", event.session_name(hook_event) + "-edited-roots").load()

    return list(dict.fromkeys(root for roots in stored.values() if isinstance(roots, list) for root in roots if isinstance(root, str)))


def work_items(hook_event: dict[str, Any]) -> list[Work]:
    roots = edited_roots(hook_event)
    named = session_key(hook_event)
    found: dict[str, Work] = {}

    if not roots:
        return []

    for root in roots:
        branch = repository.git(root, "symbolic-ref", "--quiet", "--short", "HEAD") if os.path.isdir(root) else ""
        branch_key = TICKET_KEY.search(branch)
        opened = pull_request(root) if branch else None
        title_key = TICKET_KEY.search(opened.title) if opened else None
        key = (branch_key or title_key).group(0) if branch_key or title_key else named

        if key and (key not in found or (opened and not found[key].pull_request)):
            found[key] = Work(key, opened)

    return list(found.values())[:MAXIMUM_TICKETS]


def release_kind(repository_name: str) -> str:
    for line in locations.config_lines("release"):
        words = line.split("#", 1)[0].split()

        if len(words) >= 2 and words[0].casefold() == repository_name.casefold():
            return words[1]

    return ""


def released(hook_event: dict[str, Any], work: Work) -> bool:
    try:
        text = pathlib.Path(str(hook_event.get("transcript_path") or "")).read_text(errors="replace")
    except OSError:
        return False

    names = [work.key] + ([work.pull_request.title] if work.pull_request and work.pull_request.title else [])
    lines = re.findall(r"Released [^\n\"]*? succeeded\.", text)

    return any(name in line for line in lines for name in names)


def expectation(hook_event: dict[str, Any], work: Work) -> Expectation:
    opened = work.pull_request

    if not opened or opened.state == "CLOSED":
        return Expectation(IN_PROGRESS, "you are working on it")

    if opened.state == "MERGED":
        if release_kind(opened.repository) == DEPLOYS_ON_MERGE:
            return Expectation(DONE, "its PR is merged and merging deploys it")

        if released(hook_event, work):
            return Expectation(DONE, "its production release succeeded")

        return Expectation(IN_REVIEW, "its PR is merged", awaits_release=True)

    if opened.is_draft:
        return Expectation(IN_PROGRESS, "its PR is a Draft")

    return Expectation(IN_REVIEW, "its PR is Ready", asks_link=True)


def ticket(acli: str, key: str) -> Ticket | None:
    try:
        found = json.loads(run([acli, "jira", "workitem", "view", key, "--fields", "status,assignee", "--json"], "", ACLI_TIMEOUT_SECONDS))
        fields = found["fields"]
        status = fields["status"]
    except (ValueError, KeyError, TypeError):
        return None

    category = str((status.get("statusCategory") or {}).get("key") or "")
    name = str(status.get("name") or "")
    assignee = fields.get("assignee") or {}

    if category == "new":
        name = TO_DO
    elif category == "done":
        name = DONE
    elif name not in ORDER:
        name = IN_PROGRESS

    return Ticket(name, str(assignee.get("emailAddress") or assignee.get("displayName") or ""))


def current_user(acli: str) -> str:
    store = JsonStore(HOOK_NAME, "user")
    remembered = store.load().get("email")

    if isinstance(remembered, str) and remembered:
        return remembered

    found = re.search(r"Email:\s*(\S+)", run([acli, "jira", "auth", "status"], "", ACLI_TIMEOUT_SECONDS))
    email = found.group(1) if found else ""

    if email:
        store.merge({"email": email})

    return email


def described(work: Work, expected: Expectation) -> str:
    pull_request_part = " (" + work.pull_request.url + ")" if work.pull_request else ""

    return "This is ticket work on " + work.key + pull_request_part + ", and " + expected.reason + "."


def wanted(expected: Expectation, work: Work) -> str:
    link = ", with " + work.pull_request.url + " linked to it" if expected.asks_link and work.pull_request else ""

    return "it should be " + expected.status + " and assigned to you" + link


def command_name(acli: str) -> str:
    return "acli" if not acli or shutil.which("acli") == acli else shlex.quote(acli)


def transition(cli: str, key: str, status: str) -> str:
    return "`" + cli + " jira workitem transition --key " + key + ' --status "' + status + '" --yes`'


def instructions(cli: str, work: Work, expected: Expectation, found: Ticket, me: str) -> list[str]:
    steps = []

    if ORDER.index(found.status) < ORDER.index(expected.status):
        steps.append(transition(cli, work.key, expected.status))

    if not found.assignee or (me and found.assignee.casefold() != me.casefold()):
        steps.append("`" + cli + " jira workitem assign --key " + work.key + " --assignee @me`")

    return steps


def lag_report(cli: str, work: Work, expected: Expectation, found: Ticket, me: str) -> str:
    steps = instructions(cli, work, expected, found, me)
    release = " Once its production release succeeds, move it to Done with " + transition(cli, work.key, DONE) + "." if expected.awaits_release else ""

    if not steps:
        return ""

    owner = "assigned to " + found.assignee if found.assignee else "unassigned"
    link = " Link the PR to it (" + work.pull_request.url + ") if it is not already." if expected.asks_link and work.pull_request else ""

    return (
        described(work, expected)
        + " Jira shows it "
        + found.status
        + ", "
        + owner
        + ", but "
        + wanted(expected, work)
        + ". Run "
        + " and ".join(steps)
        + "."
        + link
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


def work_report(hook_event: dict[str, Any], acli: str, work: Work) -> tuple[str, str]:
    expected = expectation(hook_event, work)
    cli = command_name(acli)

    if not acli:
        return unread_report(cli, work, expected, "acli is not installed"), "unread-" + expected.status

    found = ticket(acli, work.key)

    if not found:
        return unread_report(cli, work, expected, "acli could not read it"), "unread-" + expected.status

    me = current_user(acli)
    report = lag_report(cli, work, expected, found, me) or awaiting_release_report(cli, work, expected, found)

    return report, expected.status + "-" + found.status + "-" + found.assignee


def reports(hook_event: dict[str, Any]) -> list[str]:
    if hook_event.get("agent_id"):
        return []

    works = work_items(hook_event)

    if not works:
        return []

    acli = acli_path()
    store = JsonStore(HOOK_NAME, event.session_name(hook_event))
    reported = store.load().get("reported", [])
    found = []

    for work in works:
        report, signature = work_report(hook_event, acli, work)
        marker = work.key + ":" + signature

        if report and marker not in reported:
            found.append(report)
            reported.append(marker)

    if found:
        store.merge({"reported": reported})

    return found
