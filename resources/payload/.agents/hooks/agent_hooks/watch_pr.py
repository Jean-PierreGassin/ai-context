from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any

from agent_hooks import event, repository, shell

GH_TIMEOUT_SECONDS = 3
PUSH_OPTIONS_WITH_VALUES = frozenset({"--repo", "--receive-pack", "--exec", "-o", "--push-option"})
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
    push_target = repository.git(directory, "rev-parse", "--symbolic-full-name", "@{push}")
    remote_prefix, _, branch = push_target.removeprefix("refs/remotes/").partition("/")
    head = repository.git(directory, "rev-parse", "--verify", "--quiet", "HEAD")

    if not remote_prefix or not branch or not head:
        return ""

    return branch if head == repository.git(directory, "rev-parse", "--verify", "--quiet", "@{push}") else ""


def pushed_branches(directory: str, push_arguments: list[str]) -> list[str]:
    arguments = shell.parse_arguments(push_arguments, PUSH_OPTIONS_WITH_VALUES)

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


def without_redirects(words: list[str]) -> list[str]:
    kept: list[str] = []
    skips_next = False

    for word in words:
        if not skips_next and word not in shell.REDIRECTS:
            kept.append(word)

        skips_next = word in shell.REDIRECTS and not skips_next

    return kept


def push_context(command: shell.SimpleCommand, working_directory: str) -> str:
    global_options, subcommand, push_arguments = shell.git_invocation(without_redirects(command.words))

    if subcommand != "push":
        return ""

    base = command.directory or working_directory
    git_directory = global_options.value("-C")
    directory = shell.resolve(base, git_directory, command.variables) if git_directory else base

    if not directory or not os.path.isdir(directory):
        return ""

    branches = pushed_branches(directory, push_arguments)

    for branch in branches:
        pull_request = open_pull_request(directory, branch) if branch else ""

        if pull_request:
            return "You pushed to " + branch + ", which has an open pull request (" + pull_request + "). " + WATCH

    return ""


def pull_request_context(command: shell.SimpleCommand, output: str) -> str:
    action = command.words[1:3]

    if action == ["pr", "create"] and "/pull/" in output:
        return "You opened a pull request. " + WATCH

    if action == ["pr", "ready"] and "--undo" not in command.words:
        return "You marked the pull request ready for review. " + WATCH

    return ""


def context(hook_event: dict[str, Any]) -> str:
    command = str(hook_event.get("tool_input", {}).get("command", ""))
    response = hook_event.get("tool_response")
    output = str(response.get("stdout", "")) + str(response.get("stderr", "")) if isinstance(response, dict) else str(response or "")
    working_directory = str(hook_event.get("cwd") or os.getcwd())

    for simple_command in shell.commands(command, working_directory):
        if simple_command.name == "git":
            found = push_context(simple_command, working_directory)
        elif simple_command.name == "gh":
            found = pull_request_context(simple_command, output)
        else:
            found = ""

        if found:
            return found

    return ""


def main(arguments: list[str]) -> int:
    found = context(event.read_event())

    if found:
        event.add_context("PostToolUse", found)

    return 0
