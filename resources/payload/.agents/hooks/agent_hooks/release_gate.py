from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Callable, Iterator

from agent_hooks import chat_approval, event, gh, locations, shell

SCRIPT_NAME = "release.py"
SCRIPT_FOLDER = os.path.join("watch-pr", "scripts")
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "skills", SCRIPT_FOLDER, SCRIPT_NAME)
CANONICAL = re.compile(r"python3 +(?P<path>[\w./~-]+) +(?P<repository>[\w.-]+/[\w.-]+) +(?P<commit>[0-9a-fA-F]{7,40})")
QUESTION = re.compile(r"(?<!\S)Release (\S+)(?: #(\d+))?(?: \"[^\n]*\")?(?: at ([0-9a-fA-F]{7,40}))? to production\?(?!\S)")
MERGE_COMMIT = "select(.merged_at) | .merge_commit_sha"
SUBSTITUTION = re.compile(r"`([^`]*)`|\$\(([^()]*)\)")
GLOB_CHARACTERS = set("*?[")
SHORT_SHA_LENGTH = 7
HTTP_CLIENTS = {"curl", "wget", "http", "https", "xh"}
CIRCLECI_URL = re.compile(r"circleci[^/\s]*/(\S*)", re.IGNORECASE)
CIRCLECI_OPTIONS_WITH_VALUES = {"-c", "--config"}
READERS = {"git", "gh", "grep", "rg", "cat", "head", "tail", "less", "wc", "ls", "diff", "echo", "printf"}
INTERPRETER = re.compile(r"^(?:python[\d.]*|uv|uvx|pipx|sh|bash|zsh|dash|node|perl|ruby)$")
APPROVE = "approve"
NO_RELEASE_STEP = {"auto": ("deploys on merge", "ships automatically"), "tag": ("releases with a version tag", "ships with the next version tag")}
RERUN_SEGMENTS = {"rerun", "retry"}
DENIAL = (
    "Release to production only with the watch-pr skill's scripts/release.py, after the user says yes in chat; "
    "never call CircleCI approval endpoints or use the browser."
)
RERUN_DENIAL = "Reruns and rollbacks can deploy to production: ask the user in your reply first."
MCP_DENIAL = "circleci mcp can approve, rerun and roll back deploys outside the release script, so agents do not start it."
EXACT_FORM = (
    "Run the release script exactly as python3 " + SCRIPT + " <owner/repo> <sha>, on its own: no options, environment assignments, "
    "wrappers, redirects, substitutions or other commands, and a SHA of 7 to 40 hex characters."
)
USED = "That yes was already used for a release. Ask again in your reply before releasing again."


def all_commands(command_line: str, directory: str | None) -> Iterator[shell.SimpleCommand]:
    yield from shell.nested_commands(command_line, directory)

    for match in SUBSTITUTION.finditer(command_line):
        yield from all_commands(match.group(1) or match.group(2) or "", directory)


def spellings(command: shell.SimpleCommand) -> Iterator[str]:
    for word in command.words[1:]:
        yield word
        expanded = shell.expand(word, command.variables)

        if expanded and expanded != word:
            yield expanded


def segments(text: str) -> set[str]:
    return {segment.lower() for segment in re.split(r"[/?#]", text)}


def circleci_subcommand(command: shell.SimpleCommand) -> list[str]:
    remaining = command.words[1:]

    while remaining and remaining[0].startswith("-"):
        option = remaining.pop(0)

        if option in CIRCLECI_OPTIONS_WITH_VALUES and remaining:
            remaining.pop(0)

    return remaining


def ci_denial(command: shell.SimpleCommand) -> str:
    if command.name == "circleci":
        arguments = circleci_subcommand(command)
        paths = set().union(*map(segments, spellings(command))) if arguments[:1] == ["api"] else set()

        if arguments[:1] == ["mcp"]:
            return MCP_DENIAL
        if APPROVE in paths:
            return DENIAL
        if arguments[:1] == ["deploy"] or arguments[:2] == ["workflow", "rerun"] or paths & RERUN_SEGMENTS:
            return RERUN_DENIAL

    if command.name in HTTP_CLIENTS:
        paths = set().union(*(segments(match.group(1)) for word in spellings(command) for match in CIRCLECI_URL.finditer(word)))

        if APPROVE in paths:
            return DENIAL
        if paths & RERUN_SEGMENTS:
            return RERUN_DENIAL

    return ""


def names_the_script(command: shell.SimpleCommand, word: str) -> bool:
    lowered = word.lower()

    if any(character.isspace() for character in word):
        return SCRIPT_NAME in lowered

    name = os.path.basename(lowered)
    is_named = name == SCRIPT_NAME or (bool(GLOB_CHARACTERS & set(name)) and fnmatch.fnmatchcase(SCRIPT_NAME, name))

    if not is_named:
        return False

    resolved = shell.resolve(command.directory, word, command.variables)

    return resolved is None or os.path.normpath(os.path.dirname(resolved)).lower().endswith(os.sep + SCRIPT_FOLDER)


def mentions_script(commands: list[shell.SimpleCommand]) -> bool:
    runs_code = any(INTERPRETER.match(command.name) for command in commands)

    for command in commands:
        if command.name in READERS and not runs_code:
            continue

        words = [command.program, *command.words[1:]]
        expanded = [shell.expand(word, command.variables) or word for word in words]

        if any(names_the_script(command, word) for word in [*words, *expanded]):
            return True

    return False


def canonical(command_line: str, directory: str | None) -> tuple[str, str]:
    match = CANONICAL.fullmatch(command_line.strip())

    if not match:
        return "", ""

    path = os.path.expanduser(match["path"])

    if not os.path.isabs(path) and directory is None:
        return "", ""

    resolved = os.path.normpath(os.path.join(directory or "", path))

    return (match["repository"], match["commit"]) if resolved.endswith(os.sep + os.path.join(SCRIPT_FOLDER, SCRIPT_NAME)) else ("", "")


def release_line(repository: str) -> tuple[str, str] | None:
    lines = locations.config_lines("release")

    for line in lines:
        fields = line.partition("#")[0].split()

        if fields and fields[0].lower() == repository.lower():
            approve = [field.partition("=")[2] for field in fields[2:] if field.startswith("approve=")]
            return (fields[1].lower() if len(fields) > 1 else "", approve[0] if approve else "")

    return None


def nothing_to_release(repository: str, line: tuple[str, str] | None) -> str:
    settings = str(locations.config_file("release"))

    if line is None:
        return "No release is configured for " + repository + " in " + settings + ", so there is nothing to run or to ask the user. Say so in one line."
    if line[0] in NO_RELEASE_STEP:
        how, ships = NO_RELEASE_STEP[line[0]]
        return repository + " " + how + ", per " + settings + ", so there is nothing to run or to ask the user. Report that the merge " + ships + "."
    if not line[1]:
        return "The line for " + repository + " in " + settings + " has no approve=<job>, so the script will refuse. Report that the line needs fixing; do not ask the user to release."

    return ""


def ask_first(repository: str, commit: str, job: str) -> str:
    return "Ask the user in your reply with exactly this sentence: Release " + repository + " at " + commit + " to production? (job " + job + "). Run the script only after they say yes in chat."


def same_commit(first: str, second: str) -> bool:
    first, second = first.lower(), second.lower()

    return min(len(first), len(second)) >= SHORT_SHA_LENGTH and (first.startswith(second) or second.startswith(first))


def asks_about(repository: str, commit: str) -> Callable[[str], bool]:
    def check(reply: str) -> bool:
        questions = list(QUESTION.finditer(reply))

        if len(questions) != 1 or reply[questions[0].end() :].strip():
            return False

        named, pull, asked = questions[0].groups()

        if named.lower() not in (repository.lower(), repository.rpartition("/")[2].lower()):
            return False
        if asked:
            return same_commit(asked, commit)

        return bool(pull) and same_commit(merge_commit(repository, pull), commit)

    return check


def merge_commit(repository: str, pull: str) -> str:
    return (gh.output(["api", "repos/" + repository + "/pulls/" + pull, "--jq", MERGE_COMMIT]) or "").strip()


def named_words(repository: str, commit: str) -> frozenset[str]:
    return frozenset(chat_approval.WORD.findall((repository + " " + commit + " " + commit[:SHORT_SHA_LENGTH]).lower()))


def used_approvals() -> set[str]:
    path = locations.state_directory("release-gate") / "used"

    return set(path.read_text().split()) if path.is_file() else set()


def use_approval(approval: str) -> None:
    path = locations.state_directory("release-gate") / "used"
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "a") as used:
        used.write(approval + "\n")


def decide(command_line: str, directory: str | None, transcript: str, current_call: str) -> None:
    commands = list(all_commands(command_line, directory))
    denials = [denial for denial in map(ci_denial, commands) if denial]

    if denials:
        event.deny(denials[0])
        return

    repository, commit = canonical(command_line, directory)

    if not repository:
        if mentions_script(commands):
            event.deny(EXACT_FORM)
        return

    line = release_line(repository)
    refusal = nothing_to_release(repository, line)

    if refusal or line is None:
        event.deny(refusal)
        return

    approval = chat_approval.approval(transcript, asks_about(repository, commit), named_words(repository, commit))

    if not approval:
        event.deny(ask_first(repository, commit, line[1]))
    elif approval in used_approvals() or any(canonical(earlier, directory)[0] for earlier in chat_approval.commands_after(transcript, approval, current_call)):
        event.deny(USED)
    else:
        use_approval(approval)
        event.decide("allow", "The user approved releasing " + repository + " at " + commit + " in chat.")


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()
    decide(event.command(hook_event), hook_event.get("cwd") or None, str(hook_event.get("transcript_path") or ""), str(hook_event.get("tool_use_id") or ""))

    return 0
