from __future__ import annotations

import os
import re

from agent_hooks import event, shell


def is_interpreter(name: str) -> bool:
    return bool(re.fullmatch(r"python[\d.]*|node|php|ruby|perl", name))


def writes_files(code: str) -> bool:
    writes = (
        r"\.write_(?:text|bytes)\("
        r"|\bopen\([^\n]*?,\s*(?:mode\s*=\s*)?[\"'][rbt]*[wax+]"
        r"|\bopen\s*\([^\n]*?[\"']\+?>"
        r"|\b(?:writeFile|appendFile|createWriteStream|file_put_contents|fwrite)"
        r"|\bfopen\([^\n]*?,\s*[\"'][rbt]*[waxc+]"
        r"|\b(?:File|IO)\.write\b"
    )

    return bool(re.search(writes, code))


def inline_code(command: shell.SimpleCommand) -> str:
    code_options = {"-c", "-e", "-E", "--eval", "-p", "--print", "-r"}
    arguments = command.words[1:]

    return next((arguments[index + 1] for index, word in enumerate(arguments[:-1]) if word in code_options), "")


def edits_in_place(command: shell.SimpleCommand) -> bool:
    return command.name == "perl" and any(re.fullmatch(r"-[pnlaw0-9]*i.*", word) for word in command.words[1:])


def interpreter_writes(command: shell.SimpleCommand, heredoc_text: str) -> bool:
    fed_by_heredoc = shell.HEREDOC_WORD in command.words

    return writes_files(inline_code(command)) or (fed_by_heredoc and writes_files(heredoc_text)) or edits_in_place(command)


def heredoc_targets(command: shell.SimpleCommand) -> list[str]:
    if shell.HEREDOC_WORD not in command.words:
        return []

    targets = [target for operator, target in shell.redirects(command) if operator in (">", ">>", ">|")]

    if command.name == "tee":
        targets += [word for word in shell.without_redirects(command)[1:] if not word.startswith("-") and word != shell.HEREDOC_WORD]

    return targets


def is_scratch(path: str, directory: str) -> bool:
    if path.startswith("$"):
        return True

    temporary_roots = ["/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/", "/dev/"]
    temporary_directory = os.environ.get("TMPDIR", "")
    location = os.path.normpath(os.path.join(directory, path))

    if temporary_directory:
        temporary_roots.append(os.path.join(os.path.normpath(temporary_directory), ""))

    return location.startswith(tuple(temporary_roots))


def edits_through_shell(command_line: str, directory: str) -> bool:
    heredoc_text = "\n".join(shell.heredoc_bodies(command_line))

    for command in shell.nested_commands(command_line, directory):
        if is_interpreter(command.name) and interpreter_writes(command, heredoc_text):
            return True

        if any(not is_scratch(target, command.directory or directory) for target in heredoc_targets(command)):
            return True

    return False


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()

    if edits_through_shell(event.command(hook_event), event.working_directory(hook_event)):
        event.deny("Change files with Edit or Write, not a heredoc or a script handed to an interpreter. Write a script file first when you need one.")

    return 0
