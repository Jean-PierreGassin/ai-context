from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from agent_hooks import denylist, event, locations, pushed_changes, repository_visibility, shell
from agent_hooks.denylist import Hit, Text, UnreadableError
from agent_hooks.reported_once import ReportedOnce
from agent_hooks.watch_pr import without_redirects

HOOK_NAME = "public-repo-guard"
LIST_NAME = "public-denylist"
SHOWN_HITS = 20
HISTORY_WRITERS = {"am", "checkout", "cherry-pick", "commit", "merge", "pull", "rebase", "reset", "revert", "switch", "tag"}
TITLED_BODY = {"-t": "title", "--title": "title", "-b": "body", "--body": "body"}
TITLED_NOTES = {"-t": "title", "--title": "title", "-n": "notes", "--notes": "notes"}
GH_COMMANDS = {
    ("pr", "create"): ("PR", TITLED_BODY),
    ("pr", "edit"): ("PR", TITLED_BODY),
    ("pr", "comment"): ("PR comment", TITLED_BODY),
    ("issue", "create"): ("issue", TITLED_BODY),
    ("release", "create"): ("release", TITLED_NOTES),
    ("release", "edit"): ("release", TITLED_NOTES),
    ("gist", "create"): ("gist", {"-d": "description", "--desc": "description"}),
}
FILE_OPTIONS = {"-F": "body", "--body-file": "body", "--notes-file": "notes"}
REPOSITORY_OPTIONS = ("-R", "--repo")
OTHER_OPTIONS_WITH_VALUES = {"-B", "--base", "-H", "--head", "-a", "--assignee", "-l", "--label", "-m", "--milestone", "-r", "--reviewer", "-T", "--template", "--target", "-f", "--filename"}
STDIN = "-"
GH_ACTION_END = 3


@dataclass(frozen=True)
class Target:
    repository: str
    is_link_shared: bool
    texts: Callable[[], list[Text]]
    refusal: str = ""


def gh_action(command: shell.SimpleCommand) -> tuple[str, ...]:
    return tuple(command.words[1:GH_ACTION_END])


def heredoc_bodies(command_line: str) -> list[str]:
    return [heredoc.group(0).split("\n", 1)[1].rsplit("\n", 1)[0] for heredoc in shell.HEREDOC.finditer(command_line)]


def file_texts(command: shell.SimpleCommand, path: str, area: str, kind: str, command_line: str) -> list[Text]:
    if path == STDIN:
        return [(area + " " + kind, body) for body in heredoc_bodies(command_line)]

    resolved = shell.resolve(command.directory, path, command.variables)

    try:
        with open(resolved or path, errors="replace") as source:
            return denylist.lines(path, source.read())
    except OSError:
        raise UnreadableError(path + " does not exist yet, so it cannot be checked. Write it in an earlier command, then retry.") from None


def option_texts(area: str, kind: str, value: str, command_line: str) -> list[Text]:
    if shell.HEREDOC_WORD in value:
        return [(area + " " + kind, value), *[(area + " " + kind, body) for body in heredoc_bodies(command_line)]]

    if "$(" in value:
        raise UnreadableError("The " + area + " " + kind + " is built by a command, so it cannot be checked. Write it to a file in an earlier command, pass the file, then retry.")

    return [(area + " " + kind, value)]


def gh_texts(command: shell.SimpleCommand, arguments: shell.Arguments, command_line: str) -> list[Text]:
    area, text_options = GH_COMMANDS[gh_action(command)]
    found: list[Text] = []

    for option, kind in text_options.items():
        for value in arguments.values.get(option, []):
            found += option_texts(area, kind, value, command_line)

    for option, kind in FILE_OPTIONS.items():
        for path in arguments.values.get(option, []):
            found += file_texts(command, path, area, kind, command_line)

    for path in arguments.operands if area == "gist" else []:
        found += file_texts(command, path, area, "file", command_line)

    return found


def gh_repository(command: shell.SimpleCommand, arguments: shell.Arguments) -> str:
    named = arguments.value(*REPOSITORY_OPTIONS) or command.variables.get("GH_REPO", "")

    if named:
        return repository_visibility.from_name(named)

    linked = [repository_visibility.from_item_url(operand) for operand in arguments.operands]

    return next((name for name in linked if name), "") or repository_visibility.gh_default(command.directory or os.getcwd())


def gh_target(command: shell.SimpleCommand, command_line: str) -> Target:
    _, text_options = GH_COMMANDS[gh_action(command)]
    options_with_values = frozenset({*text_options, *FILE_OPTIONS, *REPOSITORY_OPTIONS, *OTHER_OPTIONS_WITH_VALUES})
    arguments = shell.parse_arguments(without_redirects(command.words)[GH_ACTION_END:], options_with_values)
    is_gist = command.words[1] == "gist"
    repository = "" if is_gist else gh_repository(command, arguments)

    return Target(repository, is_gist, lambda: gh_texts(command, arguments, command_line))


def push_target(command: shell.SimpleCommand, working_directory: str, follows_history_change: bool) -> Target | None:
    global_options, _, push_arguments = shell.git_invocation(without_redirects(command.words))
    base = command.directory or working_directory
    git_directory = global_options.value("-C")
    directory = shell.resolve(base, git_directory, command.variables) if git_directory else base

    if not directory or not os.path.isdir(directory):
        return None

    pushed = pushed_changes.push(directory, push_arguments)

    if pushed is None:
        return None

    refusal = "Run git push as its own command, after the commits it pushes exist, so they can be checked." if follows_history_change else ""

    return Target(repository_visibility.from_url(pushed.url or pushed.remote), False, lambda: pushed_changes.texts(pushed), refusal)


def targets(command_line: str, working_directory: str) -> Iterator[Target]:
    follows_history_change = False

    for command in shell.commands(command_line, working_directory):
        if command.name == "git":
            subcommand = shell.git_invocation(command.words)[1]
            target = push_target(command, working_directory, follows_history_change) if subcommand == "push" else None
            follows_history_change = follows_history_change or subcommand in HISTORY_WRITERS
        elif command.name == "gh" and gh_action(command) in GH_COMMANDS:
            target = gh_target(command, command_line)
        else:
            target = None

        if target:
            yield target


def described(target: Target) -> str:
    if target.is_link_shared:
        return "a gist"

    visibility = repository_visibility.visibility(target.repository).lower() or "of unknown visibility"

    return (target.repository or "a repository") + " (" + visibility + ")"


def refusal(found: list[Target], hook_event: dict[str, Any]) -> str:
    list_path = locations.config_file(LIST_NAME)

    if not list_path.exists():
        if ReportedOnce(HOOK_NAME, event.session_name(hook_event)).is_first("missing-list"):
            event.notify("No " + LIST_NAME + " at " + str(list_path) + ", so nothing pushed or posted to a public repository is checked for private terms.")

        return ""

    try:
        patterns = denylist.load(list_path)
    except denylist.InvalidPatternError as error:
        return "The " + LIST_NAME + " at " + str(list_path) + " has an invalid pattern on line " + str(error.line_number) + ". Fix it, then retry."

    exposed = [target for target in found if target.is_link_shared or not repository_visibility.is_private(target.repository)]
    refusals = [target.refusal for target in exposed if target.refusal]

    if refusals:
        return refusals[0]

    try:
        hits = {target: denylist.scan(patterns, target.texts()) for target in exposed}
    except UnreadableError as error:
        return str(error)

    return report({target: found_hits for target, found_hits in hits.items() if found_hits})


def report(hits: dict[Target, list[Hit]]) -> str:
    if not hits:
        return ""

    places = ", ".join(described(target) for target in hits)
    every_hit = [hit for target_hits in hits.values() for hit in target_hits]
    listed = ["- " + hit.location + ' matches "' + hit.matched + '"' for hit in every_hit[:SHOWN_HITS]]
    hidden_count = len(every_hit) - len(listed)
    hidden = ["- and " + str(hidden_count) + " more"] if hidden_count else []

    return "\n".join(
        [
            "This would publish terms from your " + LIST_NAME + " to " + places + ":",
            *listed,
            *hidden,
            "Remove each one (reword the commit or rename the file for a push), then retry.",
        ]
    )


def main(arguments: list[str]) -> int:
    try:
        hook_event = event.read_event()
        command_line = str(hook_event.get("tool_input", {}).get("command", ""))
        found = list(targets(command_line, str(hook_event.get("cwd") or os.getcwd())))
        reason = refusal(found, hook_event) if found else ""
    except Exception as error:
        reason = "The public repository check failed (" + type(error).__name__ + "), so this is blocked until it works again."

    if reason:
        event.deny(reason)

    return 0
