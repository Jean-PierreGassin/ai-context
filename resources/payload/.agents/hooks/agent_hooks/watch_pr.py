from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Any

from agent_hooks import event, gh, repository, shell

GH_TIMEOUT_SECONDS = 3
PULL_REQUEST_URL = re.compile(r"https://\S+/pull/\d+")
ALREADY_EXISTS = "already exists"
NO_BRANCH_PUSH_FLAGS = {"--tags", "--delete", "-d", "--dry-run", "-n", "--mirror", "--all", "--branches", "--prune"}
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


def open_pull_request(directory: str, branch: str) -> str:
    if not shutil.which("gh"):
        return ""

    try:
        completed = subprocess.run(
            ["gh", "pr", "view", branch, "--json", "state,url"],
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
        return ""

    is_open = isinstance(pull_request, dict) and pull_request.get("state") == "OPEN"

    return str(pull_request.get("url") or branch) if is_open else ""


def push_context(command: shell.SimpleCommand, working_directory: str) -> str:
    global_options, subcommand, push_arguments = shell.git_invocation(shell.without_redirects(command))

    if subcommand != "push":
        return ""

    directory = shell.git_directory(command.directory or working_directory, global_options, command.variables)

    if not directory or not os.path.isdir(directory):
        return ""

    branches = pushed_branches(directory, push_arguments)

    for branch in branches:
        pull_request = open_pull_request(directory, branch) if branch else ""

        if pull_request:
            return "You pushed to " + branch + ", which has an open pull request (" + pull_request + "). " + WATCH

    return ""


def assignment(url: str, directory: str) -> str:
    found = gh.output(["pr", "view", url, "--json", "assignees"], directory)

    try:
        assignees = json.loads(found)["assignees"] if found is not None else None
    except (ValueError, KeyError, TypeError):
        assignees = None

    if assignees:
        return ""

    if assignees is not None and gh.output(["pr", "edit", url, "--add-assignee", "@me"], directory) is not None:
        return "It had no assignee, so this hook assigned you. "

    return "Assign the author: it may have no assignee and this hook could not check or set one, so run gh pr edit " + url + " --add-assignee @me. "


def pull_request_context(command: shell.SimpleCommand, output: str, directory: str) -> str:
    action = command.words[1:3]
    opened = action == ["pr", "create"] and ALREADY_EXISTS not in output
    created = PULL_REQUEST_URL.findall(output) if opened else []

    if created:
        return "You opened a pull request. " + assignment(created[-1], directory) + WATCH

    if action == ["pr", "ready"] and "--undo" not in command.words:
        return "You marked the pull request ready for review. " + WATCH

    return ""


def context(hook_event: dict[str, Any]) -> str:
    response = hook_event.get("tool_response")
    output = str(response.get("stdout", "")) + str(response.get("stderr", "")) if isinstance(response, dict) else str(response or "")
    working_directory = event.working_directory(hook_event)
    commands = list(shell.nested_commands(event.command(hook_event), working_directory))

    for simple_command in commands:
        found = pull_request_context(simple_command, output, simple_command.directory or working_directory) if simple_command.name == "gh" else ""

        if found:
            return found

    for simple_command in commands:
        found = push_context(simple_command, working_directory) if simple_command.name == "git" else ""

        if found:
            return found

    return ""


def main(arguments: list[str]) -> int:
    found = context(event.read_event())

    if found:
        event.add_context("PostToolUse", found)

    return 0
