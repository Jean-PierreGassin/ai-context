import os
import pathlib
import re
import sys

from approvals import git_parts, push_targets
from changes import added_lines, last_commit, output_of, repository, setting, try_git, untracked_lines
from github import action_of, target_repository, value_of, writes_through_api
from shell import Command, resolve

SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_\w{36}|\bgithub_pat_\w{22}|\bsk-[\w-]{32}"
    r"|\bxox[abprs]-[\w-]{20}|\bAIza[\w-]{35}|\bglpat-[\w-]{20}|\bnpm_\w{36}|\bsk_live_\w{24}"
)


def is_public(name: str) -> bool:
    visibility = output_of(["gh", "repo", "view", name, "--json", "visibility", "--jq", ".visibility"])

    return visibility.upper() not in {"PRIVATE", "INTERNAL"}


def committed_text(directory: str, command_line: str, files: list[str]) -> str:
    lines = added_lines(directory, last_commit(directory)) | untracked_lines(directory) if files else {}
    added = [line for path in files for line in [f"+++ b/{path}", *lines.get(path, {}).values()]]

    return "\n".join([command_line, *added, ""])


def pushed_text(directory: str, arguments: list[str], branch: str) -> str:
    remote, names = push_targets(arguments)
    named = [name.lstrip("+").partition(":")[0] for name in names or [branch]]
    sources = [name for name in named if name and try_git(directory, "rev-parse", "--verify", name)] or ["HEAD"]
    waiting = (*sources, "--not", f"--remotes={remote}")
    messages = try_git(directory, "log", "--format=%B", *waiting)
    diff = try_git(directory, "log", "-p", "-U0", "--format=", *waiting)

    return "\n".join([*names, messages, *(line for line in diff.splitlines() if line.startswith("+"))])


def posted_text(command: Command, command_line: str) -> str:
    longest_path = 1000
    words = re.split(r"[\s=\"'()`]+", command_line)
    paths = [pathlib.Path(resolve(command.directory, word)) for word in words if len(word) < longest_path]

    texts = [path.read_text(errors="replace") for path in paths if os.path.isfile(path)]  # noqa: PTH113, RUF100

    return "\n".join([command_line, *texts])


def outgoing(command: Command, command_line: str, committed: str, branch: str) -> tuple[str, str]:
    directory, subcommand, arguments = git_parts(command) if command.name == "git" else ("", "", [])

    if subcommand == "push":
        return repository(directory, push_targets(arguments)[0]), committed + pushed_text(directory, arguments, branch)

    if action_of(command) == "repo create" and "--push" in command.words and "--public" in command.words:
        return "", committed + pushed_text(command.directory, ["new"], branch)

    return posted(command, command_line)


def posted(command: Command, command_line: str) -> tuple[str, str]:
    if action_of(command).startswith("gist "):
        return "", posted_text(command, command_line)

    is_api_write = action_of(command).startswith("api ") and writes_through_api(command.words)
    is_post = is_api_write or action_of(command).endswith((" create", " new", " edit", " comment", " review", " merge"))

    return (target_repository(command), posted_text(command, command_line)) if is_post else ("", "")


def private_parts(text: str) -> list[str]:
    environment_file = r"^\+\+\+ b/((?:.*/)?\.env(?:\.(?!example|sample|dist|test)\w+)?)$"
    terms = [re.compile(term, re.IGNORECASE) for term in setting("public-denylist")]
    found = [f"a secret starting {match[0][:8]}" for match in SECRET.finditer(text)]
    found += [f"the file {match[1]}" for match in re.finditer(environment_file, text, re.MULTILINE)]

    return found + [f"the private term {match[0]}" for term in terms for match in term.finditer(text)]


def refusal(name: str, text: str) -> str:
    found = private_parts(text)

    if not found or (name and not is_public(name)):
        return ""

    return f"This would publish {', '.join(dict.fromkeys(found))} in {name or 'public'}. Take it out first."


def substituted_body(command: Command, command_line: str) -> str:
    """A heredoc body is on the command line; a body like `$(cat file)` is in the file it names."""
    return command_line if "<<" in command_line else posted_text(command, command_line)


def harness_detail(command: Command, command_line: str) -> str:
    if action_of(command) not in ("pr create", "pr new", "pr edit"):
        return ""

    body, file = value_of(command.words, "-b", "--body"), value_of(command.words, "-F", "--body-file")
    body_file = pathlib.Path(resolve(command.directory, file or "."))
    posted = [
        value_of(command.words, "-t", "--title"),
        body,
        substituted_body(command, command_line) if "\x00" in body or file == "-" else "",
    ]
    posted.append(body_file.read_text(errors="replace") if body_file.is_file() else "")
    tool_output = (
        r"\bL[0-3] \((?:summary only|you check the result|you read the diff|you decide)\):"
        r"|final check (?:passed|missing) on [0-9a-f]{7,}|(?m:^final check: (?:pass|review needed|not run|fail|stopped)$)"
    )
    found = dict.fromkeys(match[0] for match in re.finditer(tool_output, "\n".join(posted)))

    return f"Pull requests describe the change for people. Take out {', '.join(found)}." if found else ""


def problem(command: Command, command_line: str, committed: str, branch: str) -> str:
    return refusal(*outgoing(command, command_line, committed, branch))


def check_push(remote: str) -> str:
    pushed = [line.split() for line in sys.stdin]
    names = [f"{commit}:{target}" for _, commit, target, _ in pushed if commit.strip("0")]

    if not names or not setting("public-denylist"):
        return ""

    return refusal(repository(".", remote), pushed_text(".", [remote, *names], ""))


if __name__ == "__main__":
    sys.exit(check_push(sys.argv[1]) or 0)
