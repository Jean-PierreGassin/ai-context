from __future__ import annotations

import pathlib
import re
import subprocess

from approvals import git_parts, target_repository, value_of
from changes import added_lines, repository, setting, try_git, untracked_lines
from shell import Command, resolve

SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_\w{36}|\bgithub_pat_\w{22}|\bsk-[\w-]{32}"
    r"|\bxox[abprs]-[\w-]{20}|\bAIza[\w-]{35}|\bglpat-[\w-]{20}|\bnpm_\w{36}|\bsk_live_\w{24}"
)


def is_public(name: str) -> bool:
    command = ["gh", "repo", "view", name, "--json", "visibility", "--jq", ".visibility"]
    found = subprocess.run(command, capture_output=True, text=True, check=False)

    return found.stdout.strip().upper() not in {"PRIVATE", "INTERNAL"}


def pushed_text(directory: str, arguments: list[str]) -> str:
    names = [word for word in arguments if not word.startswith("-")][1:]
    sources = [name.lstrip("+").partition(":")[0] for name in names] or ["HEAD"]
    commits = try_git(directory, "log", "-p", "-U0", "--format=%B", *filter(None, sources), "--not", "--remotes")
    waiting = {**added_lines(directory, "HEAD"), **untracked_lines(directory)}

    return "\n".join([commits, *(line for lines in waiting.values() for line in lines.values())])


def posted_text(command: Command, command_line: str) -> str:
    file = value_of(command.words, "-F", "--body-file", "--notes-file")
    path = pathlib.Path(resolve(command.directory, file)) if file not in ("", "-") else None

    return command_line + (path.read_text(errors="replace") if path and path.is_file() else "")


def outgoing(command: Command, command_line: str) -> tuple[str, str]:
    directory, subcommand, arguments = git_parts(command) if command.name == "git" else ("", "", [])

    if subcommand == "push":
        return repository(directory), pushed_text(directory, arguments)

    if command.name == "gh" and command.action == "gist create":
        return "", posted_text(command, command_line)

    if command.name == "gh" and command.action.endswith((" create", " edit", " comment", " review")):
        return target_repository(command), posted_text(command, command_line)

    return "", ""


def problem(command: Command, command_line: str) -> str:
    name, text = outgoing(command, command_line)
    environment_file = r"^\+\+\+ b/((?:.*/)?\.env(?:\.(?!example|sample|dist|test)\w+)?)$"
    terms = [re.compile(term, re.IGNORECASE) for term in setting("public-denylist")]
    found = [f"a secret starting {match[0][:8]}" for match in SECRET.finditer(text)]
    found += [f"the file {match[1]}" for match in re.finditer(environment_file, text, re.MULTILINE)]
    found += [f"the private term {match[0]}" for term in terms for match in term.finditer(text)]

    if not found or (name and not is_public(name)):
        return ""

    return f"This would publish {', '.join(dict.fromkeys(found))} in {name or 'a gist'}. Take it out of the commits and text first."
