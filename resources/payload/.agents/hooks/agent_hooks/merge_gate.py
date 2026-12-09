from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator

from agent_hooks import event, locations, repository, shell

REASON = "Merging is the user's call. Ask them first."
HEADLESS_ENTRYPOINTS = ("sdk-", "mcp")
GH_TIMEOUT_SECONDS = 3
UNKNOWN_REPOSITORY = ""
PULL_REQUEST_MERGE = ["pr", "merge"]
MERGE_ARGUMENTS_START = 1 + len(PULL_REQUEST_MERGE)
API_SUBCOMMAND = ["api"]
API_ARGUMENTS_START = 1 + len(API_SUBCOMMAND)
MERGE_OPTIONS_WITH_VALUES = frozenset(
    {"-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email", "--match-head-commit"}
)
API_OPTIONS_WITH_VALUES = frozenset(
    {"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"}
)
PUSH_OPTIONS_WITH_VALUES = frozenset({"--repo", "--receive-pack", "--exec", "-o", "--push-option"})
PUSH_EVERY_BRANCH = {"--all", "--mirror", "--branches"}
REPOSITORY_URL = re.compile(r"(?:^|[/:])(?P<owner>[\w.-]+)/(?P<name>[\w.-]+?)(?:\.git)?/?$")
PULL_REQUEST_URL = re.compile(r"/(?P<owner>[\w.-]+)/(?P<name>[\w.-]+)/pull/\d+")
API_MERGE_PATH = re.compile(r"^/?repos/(?P<owner>[^/]+)/(?P<name>[^/]+)/pulls/\d+/merge/?$")
PLACEHOLDERS = {"{owner}", ":owner", "{repo}", ":repo"}
BRANCH_REF_PREFIX = "refs/heads/"


def is_headless() -> bool:
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith(HEADLESS_ENTRYPOINTS)


def allowed_repositories() -> set[str]:
    config = locations.config_file("merge-allowed")
    lines = config.read_text().splitlines() if config.is_file() else []

    return {line.strip().lower() for line in lines if line.strip()}


def repository_from_url(url: str) -> str:
    match = REPOSITORY_URL.search(url.strip())

    return (match["owner"] + "/" + match["name"]).lower() if match else UNKNOWN_REPOSITORY


def remote_repository(directory: str, remote: str) -> str:
    return repository_from_url(repository.git(directory, "remote", "get-url", remote) or remote)


def gh_default_repository(command: shell.SimpleCommand) -> str:
    assigned = dict(assignment.split("=", 1) for assignment in command.assignments)
    named = assigned.get("GH_REPO") or command.variables.get("GH_REPO")

    if named:
        return repository_from_url(named)

    if command.directory is None:
        return UNKNOWN_REPOSITORY

    resolved = repository.git(command.directory, "config", "--get-regexp", r"^remote\..*\.gh-resolved$").splitlines()
    remotes = [key.removeprefix("remote.").removesuffix(".gh-resolved") for key, _, value in (line.partition(" ") for line in resolved) if value == "base"]

    return remote_repository(command.directory, remotes[0] if remotes else "origin")


def pull_request_merge(command: shell.SimpleCommand) -> str:
    arguments = shell.parse_arguments(command.words[MERGE_ARGUMENTS_START:], MERGE_OPTIONS_WITH_VALUES)
    named = arguments.value("-R", "--repo")
    urls = [match for match in map(PULL_REQUEST_URL.search, arguments.operands) if match]

    if named:
        return repository_from_url(named)

    if urls:
        return (urls[0]["owner"] + "/" + urls[0]["name"]).lower()

    return gh_default_repository(command)


def api_merge(command: shell.SimpleCommand) -> Iterator[str]:
    arguments = shell.parse_arguments(command.words[API_ARGUMENTS_START:], API_OPTIONS_WITH_VALUES)
    paths = [match for match in map(API_MERGE_PATH.match, arguments.operands) if match]

    if not paths or arguments.value("-X", "--method").upper() != "PUT":
        return

    owner, name = paths[0]["owner"], paths[0]["name"]

    yield gh_default_repository(command) if {owner, name} & PLACEHOLDERS else (owner + "/" + name).lower()


def default_branch(directory: str, remote: str, target: str) -> str:
    head = repository.git(directory, "symbolic-ref", "--quiet", "--short", "refs/remotes/" + remote + "/HEAD")

    if head:
        return head.removeprefix(remote + "/")

    try:
        result = subprocess.run(
            ["gh", "repo", "view", target, "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name"],
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""

    return result.stdout.strip() if result.returncode == 0 else ""


def destination(refspec: str, current_branch: str) -> str:
    source, separator, target = refspec.removeprefix("+").partition(":")
    branch = target if separator else source

    return current_branch if branch == "HEAD" else branch.removeprefix(BRANCH_REF_PREFIX)


def push_to_default_branch(command: shell.SimpleCommand, allowed: set[str]) -> Iterator[str]:
    global_options, subcommand, push_words = shell.git_invocation(command.words)

    if subcommand != "push":
        return

    named_directory = global_options.value("-C")
    directory = shell.resolve(command.directory, named_directory, command.variables) if named_directory else command.directory

    if directory is None:
        yield UNKNOWN_REPOSITORY
        return

    arguments = shell.parse_arguments(push_words, PUSH_OPTIONS_WITH_VALUES)
    current_branch = repository.git(directory, "branch", "--show-current")
    upstream_remote = repository.git(directory, "config", "branch." + current_branch + ".remote") if current_branch else ""
    remote = arguments.operands[0] if arguments.operands else upstream_remote or "origin"
    target = remote_repository(directory, remote)

    if target in allowed:
        return

    branch = default_branch(directory, remote, target)
    refspecs = arguments.operands[1:] or [current_branch]

    if not branch or arguments.flags & PUSH_EVERY_BRANCH or any(destination(refspec, current_branch) == branch for refspec in refspecs):
        yield target


def merges(command: shell.SimpleCommand, allowed: set[str]) -> Iterator[str]:
    if command.name == "gh" and command.words[1:MERGE_ARGUMENTS_START] == PULL_REQUEST_MERGE:
        yield pull_request_merge(command)
    elif command.name == "gh" and command.words[1:API_ARGUMENTS_START] == API_SUBCOMMAND:
        yield from api_merge(command)
    elif command.name == "git":
        yield from push_to_default_branch(command, allowed)


def main(arguments: list[str]) -> int:
    if not is_headless():
        return 0

    hook_event = event.read_event()
    allowed = allowed_repositories()
    commands = shell.nested_commands(hook_event.get("tool_input", {}).get("command", ""), hook_event.get("cwd") or None)

    if any(target not in allowed for command in commands for target in merges(command, allowed)):
        event.deny(REASON)

    return 0
