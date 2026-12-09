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
GH_RESOLVED_TO_REMOTE = "base"
MERGE_OPTIONS_WITH_VALUES = frozenset(
    {"-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email", "--match-head-commit"}
)
API_OPTIONS_WITH_VALUES = frozenset(
    {"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"}
)
API_FIELD_OPTIONS = ("-f", "--raw-field", "-F", "--field")
API_MERGE_METHODS = {"pulls": "PUT", "merges": "POST"}
GRAPHQL_ENDPOINT = "graphql"
GRAPHQL_MERGE_MUTATION = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge)\b")
PUSH_EVERY_BRANCH = {"--all", "--mirror", "--branches"}
PUSH_DRY_RUN = {"--dry-run", "-n"}
PUSH_TAGS = "--tags"
REPOSITORY_URL = re.compile(r"(?:^|[/:])(?P<owner>[\w.-]+)/(?P<name>[\w.-]+?)(?:\.git)?/?$")
PULL_REQUEST_URL = re.compile(r"/(?P<owner>[\w.-]+)/(?P<name>[\w.-]+)/pull/\d+")
API_MERGE_PATH = re.compile(r"^(?:https?://[^/]+/(?:api/v3/)?)?/?repos/(?P<owner>[^/]+)/(?P<name>[^/]+)/(?P<resource>pulls/\d+/merge|merges)/?$")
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

    for line in repository.git(command.directory, "config", "--get-regexp", r"^remote\..*\.gh-resolved$").splitlines():
        key, _, resolved = line.partition(" ")
        remote = key.removeprefix("remote.").removesuffix(".gh-resolved")

        if resolved:
            return remote_repository(command.directory, remote) if resolved == GH_RESOLVED_TO_REMOTE else repository_from_url(resolved)

    return remote_repository(command.directory, "origin")


def pull_request_merge(command: shell.SimpleCommand) -> Iterator[str]:
    if command.words[1:2] != ["pr"]:
        return

    arguments = shell.parse_arguments(command.words[2:], MERGE_OPTIONS_WITH_VALUES)

    if arguments.operands[:1] != ["merge"]:
        return

    named = arguments.value("-R", "--repo")
    urls = [match for match in map(PULL_REQUEST_URL.search, arguments.operands[1:]) if match]

    if named:
        yield repository_from_url(named)
    elif urls:
        yield (urls[0]["owner"] + "/" + urls[0]["name"]).lower()
    else:
        yield gh_default_repository(command)


def file_text(directory: str | None, path: str) -> str:
    try:
        with open(os.path.join(directory or "", path), errors="replace") as source:
            return source.read()
    except OSError:
        return ""


def request_bodies(command: shell.SimpleCommand, arguments: shell.Arguments) -> list[str]:
    fields = [value.partition("=")[2] for option in API_FIELD_OPTIONS for value in arguments.values.get(option, [])]
    files = [field.removeprefix("@") for field in fields if field.startswith("@")] + arguments.values.get("--input", [])

    return fields + [file_text(command.directory, path) for path in files]


def api_merge(command: shell.SimpleCommand) -> Iterator[str]:
    if command.words[1:2] != ["api"]:
        return

    arguments = shell.parse_arguments(command.words[2:], API_OPTIONS_WITH_VALUES)
    bodies = request_bodies(command, arguments)
    method = arguments.value("-X", "--method").upper() or ("POST" if bodies else "GET")

    for endpoint in arguments.operands:
        match = API_MERGE_PATH.match(endpoint)

        if endpoint == GRAPHQL_ENDPOINT and any(GRAPHQL_MERGE_MUTATION.search(body) for body in bodies):
            yield UNKNOWN_REPOSITORY
        elif match and method == API_MERGE_METHODS[match["resource"].partition("/")[0]]:
            owner, name = match["owner"], match["name"]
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
    global_options, subcommand, push_words = shell.git_invocation(shell.without_redirects(command.words))

    if subcommand != "push":
        return

    named_directory = global_options.value("-C")
    directory = shell.resolve(command.directory, named_directory, command.variables) if named_directory else command.directory

    if directory is None:
        yield UNKNOWN_REPOSITORY
        return

    arguments = shell.parse_arguments(push_words, shell.PUSH_OPTIONS_WITH_VALUES)
    remote_operand, *refspecs = arguments.operands or [""]
    push_remote, push_branch = repository.push_destination(directory, *global_options.values.get("-c", []))
    pushes_every_branch = bool(arguments.flags & PUSH_EVERY_BRANCH)
    moves_no_branch = not refspecs and not pushes_every_branch and (PUSH_TAGS in arguments.flags or not push_branch)

    if arguments.flags & PUSH_DRY_RUN or moves_no_branch:
        return

    remote = remote_operand or push_remote or "origin"
    target = remote_repository(directory, remote)

    if target in allowed:
        return

    branch = default_branch(directory, remote, target)
    current_branch = repository.git(directory, "branch", "--show-current")
    destinations = [destination(refspec, current_branch) for refspec in refspecs] or [push_branch]

    if not branch or pushes_every_branch or branch in destinations:
        yield target


def merges(command: shell.SimpleCommand, allowed: set[str]) -> Iterator[str]:
    if command.name == "gh":
        yield from pull_request_merge(command)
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
