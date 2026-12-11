from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Any

from agent_hooks import event, gh, repository, shell
from agent_hooks.reported_once import ReportedOnce

GH_TIMEOUT_SECONDS = 3
PULL_REQUEST_URL = re.compile(r"https://\S+/pull/\d+")
ALREADY_EXISTS = "already exists"
NO_BRANCH_PUSH_FLAGS = {"--tags", "--delete", "-d", "--dry-run", "-n", "--mirror", "--all", "--branches", "--prune"}
FINISHED_STATES = ("MERGED", "CLOSED")
WATCH = "Keep watching it for CI, conflicts and review feedback with the watch-pr skill until it is merged or closed."


def short_branch(reference: str) -> str:
    return reference.removeprefix("refs/heads/")


def is_pushed(directory: str, remote: str, source: str, branch: str) -> bool:
    local = repository.git(directory, "rev-parse", "--verify", "--quiet", source + "^{commit}")
    tracking = repository.git(directory, "rev-parse", "--verify", "--quiet", "refs/remotes/" + remote + "/" + branch)

    return bool(local) and local == tracking


def refspec_branch(directory: str, remote: str, refspec: str) -> str:
    source, _, destination = refspec.removeprefix("+").partition(":")

    if not source:
        return ""

    source_name = repository.git(directory, "rev-parse", "--symbolic-full-name", source)
    current = repository.git(directory, "symbolic-ref", "--quiet", "HEAD") if source == "HEAD" else source_name
    target = destination or current

    if not current.startswith("refs/heads/") or target.startswith("refs/tags/"):
        return ""

    branch = short_branch(target)

    return branch if is_pushed(directory, remote, source, branch) else ""


def upstream_branch(directory: str) -> str:
    _, branch = repository.push_destination(directory)
    head = repository.git(directory, "rev-parse", "--verify", "--quiet", "HEAD")

    if not branch or not head:
        return ""

    return branch if head == repository.git(directory, "rev-parse", "--verify", "--quiet", "@{push}") else ""


def pushed_branches(directory: str, push_arguments: list[str]) -> list[str]:
    arguments = shell.parse_arguments(push_arguments, shell.PUSH_OPTIONS_WITH_VALUES)

    if arguments.flags & NO_BRANCH_PUSH_FLAGS:
        return []

    if len(arguments.operands) < 2:
        return [upstream_branch(directory)]

    remote, *refspecs = arguments.operands

    return [refspec_branch(directory, remote, refspec) for refspec in refspecs]


def pull_request_view(directory: str, target: list[str], fields: str) -> dict[str, Any]:
    if not shutil.which("gh"):
        return {}

    try:
        completed = subprocess.run(
            ["gh", "pr", "view", *target, "--json", fields],
            cwd=directory,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        pull_request = json.loads(completed.stdout) if completed.returncode == 0 else {}
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {}

    return pull_request if isinstance(pull_request, dict) else {}


def open_pull_request(directory: str, branch: str) -> str:
    pull_request = pull_request_view(directory, [branch], "state,url")

    return str(pull_request.get("url") or branch) if pull_request.get("state") == "OPEN" else ""


def current_branch(directory: str) -> str:
    return short_branch(repository.git(directory, "symbolic-ref", "--quiet", "HEAD"))


def ready_reminder(command: shell.SimpleCommand, directory: str) -> list[tuple[str, str]]:
    ready_options_with_values = frozenset({"-R", "--repo"})
    gh_pr_ready_words = 3
    arguments = shell.parse_arguments(command.words[gh_pr_ready_words:], ready_options_with_values)
    repositories = arguments.values.get("--repo", []) + arguments.values.get("-R", [])
    repository_option = ["--repo", repositories[-1]] if repositories else []
    target = arguments.operands[:1] or ([] if repositories else [current_branch(directory)])
    pull_request = pull_request_view(directory, target + repository_option, "state,url")

    if "--undo" in arguments.flags or pull_request.get("state") in FINISHED_STATES:
        return []

    reminder_key = str(pull_request.get("url") or " ".join(target + repository_option))

    return [(reminder_key, "You marked the pull request ready for review. " + WATCH)]


def push_reminders(command: shell.SimpleCommand, working_directory: str) -> list[tuple[str, str]]:
    global_options, subcommand, push_arguments = shell.git_invocation(shell.without_redirects(command))

    if subcommand != "push":
        return []

    directory = shell.git_directory(command.directory or working_directory, global_options, command.variables)

    if not directory or not os.path.isdir(directory):
        return []

    reminders = []

    for branch in pushed_branches(directory, push_arguments):
        pull_request = open_pull_request(directory, branch) if branch else ""

        if pull_request:
            reminders.append((pull_request, "You pushed to " + branch + ", which has an open pull request (" + pull_request + "). " + WATCH))

    return reminders


def assignment(url: str, directory: str, pull_request: dict[str, Any]) -> str:
    assignees = pull_request.get("assignees")

    if assignees:
        return ""

    if isinstance(assignees, list) and gh.output(["pr", "edit", url, "--add-assignee", "@me"], directory) is not None:
        return "It had no assignee, so this hook assigned you. "

    return "Assign the author: it may have no assignee and this hook could not check or set one, so run gh pr edit " + url + " --add-assignee @me. "


def pull_request_reminders(command: shell.SimpleCommand, output: str, directory: str) -> list[tuple[str, str]]:
    action = command.words[1:3]

    if action == ["pr", "ready"]:
        return ready_reminder(command, directory)

    opened = action == ["pr", "create"] and ALREADY_EXISTS not in output
    created = PULL_REQUEST_URL.findall(output) if opened else []

    if not created:
        return []

    pull_request = pull_request_view(directory, [created[-1]], "assignees,state")

    if pull_request.get("state") in FINISHED_STATES:
        return []

    return [(created[-1], "You opened a pull request. " + assignment(created[-1], directory, pull_request) + WATCH)]


def reminders(hook_event: dict[str, Any]) -> list[tuple[str, str]]:
    response = hook_event.get("tool_response")
    output = str(response.get("stdout", "")) + str(response.get("stderr", "")) if isinstance(response, dict) else str(response or "")
    working_directory = event.working_directory(hook_event)
    commands = list(shell.nested_commands(event.command(hook_event), working_directory))
    found = []

    for simple_command in commands:
        found += pull_request_reminders(simple_command, output, simple_command.directory or working_directory) if simple_command.name == "gh" else []

    for simple_command in commands:
        found += push_reminders(simple_command, working_directory) if simple_command.name == "git" else []

    return found


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    reported = ReportedOnce("watch-pr", event.agent_name(hook_event))
    new_reminders = [text for reminder_key, text in reminders(hook_event) if reported.is_first(reminder_key)]

    if new_reminders:
        event.add_context("PostToolUse", "\n".join(new_reminders))

    return 0
