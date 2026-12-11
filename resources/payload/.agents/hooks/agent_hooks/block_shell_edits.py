from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass

from agent_hooks import event, repository, shell


@dataclass(frozen=True)
class Interpreter:
    family: str
    options_with_values: frozenset[str]
    attached_options: frozenset[str]
    code_options: frozenset[str]
    script_options: frozenset[str]


@dataclass(frozen=True)
class Feed:
    text: str = ""
    from_heredoc: bool = False


def interpreter(name: str) -> Interpreter | None:
    family = "python" if re.fullmatch(r"python[\d.]*", name) else name
    interpreters = {
        "python": Interpreter("python", frozenset({"-c", "-m", "-W", "-X", "-Q"}), frozenset(), frozenset({"-c"}), frozenset({"-m"})),
        "node": Interpreter(
            "node",
            frozenset({"-e", "--eval", "-p", "--print", "-r", "--require", "--import", "--loader", "--input-type", "-C", "--conditions"}),
            frozenset(),
            frozenset({"-e", "--eval", "-p", "--print"}),
            frozenset(),
        ),
        "php": Interpreter("php", frozenset({"-r", "-f", "-d", "-c", "-z", "-B", "-R", "-F", "-E"}), frozenset(), frozenset({"-r"}), frozenset({"-f"})),
        "ruby": Interpreter("ruby", frozenset({"-e", "-r", "-I", "-C", "-E", "-F"}), frozenset({"-i"}), frozenset({"-e"}), frozenset()),
        "perl": Interpreter("perl", frozenset({"-e", "-E", "-I", "-M", "-m", "-x", "-C", "-d", "-D", "-F"}), frozenset({"-i"}), frozenset({"-e", "-E"}), frozenset()),
    }

    return interpreters.get(family)


def literal_path(node: ast.AST, known: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value

    if isinstance(node, ast.Name):
        return known.get(node.id)

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = literal_path(node.left, known), literal_path(node.right, known)

        return os.path.join(left, right) if left and right else None

    function = node.func if isinstance(node, ast.Call) else None
    function_name = function.id if isinstance(function, ast.Name) else function.attr if isinstance(function, ast.Attribute) else ""

    if isinstance(node, ast.Call) and function_name in ("Path", "PurePath", "PosixPath") and node.args:
        return literal_path(node.args[0], known)

    return None


def open_mode(call: ast.Call, position: int) -> str:
    keyword_mode = next((keyword.value for keyword in call.keywords if keyword.arg == "mode"), None)
    mode = call.args[position] if len(call.args) > position else keyword_mode

    return mode.value if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else ""


def written_path(call: ast.Call, known: dict[str, str]) -> str | None:
    function = call.func

    if isinstance(function, ast.Attribute) and function.attr in ("write_text", "write_bytes"):
        return literal_path(function.value, known)

    if isinstance(function, ast.Name) and function.id == "open" and call.args and set("wax+") & set(open_mode(call, 1)):
        return literal_path(call.args[0], known)

    if isinstance(function, ast.Attribute) and function.attr == "open" and set("wax+") & set(open_mode(call, 0)):
        return literal_path(function.value, known)

    return None


def python_targets(code: str) -> list[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []

    known: dict[str, str] = {}
    assignments = [node for node in ast.walk(tree) if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)]
    assigned_names = [assignment.targets[0].id for assignment in assignments if isinstance(assignment.targets[0], ast.Name)]

    for assignment in assignments:
        name = assignment.targets[0].id if isinstance(assignment.targets[0], ast.Name) else ""
        value = literal_path(assignment.value, known)

        if value and assigned_names.count(name) == 1:
            known[name] = value

    return [target for node in ast.walk(tree) if isinstance(node, ast.Call) and (target := written_path(node, known))]


def code_targets(family: str, code: str) -> list[str]:
    if family == "python":
        return python_targets(code)

    quoted_path = r"(['\"`])(?P<path>[^'\"`]+)\1"
    writes = {
        "node": [r"\b(?:writeFileSync|appendFileSync|writeFile|appendFile|createWriteStream)\(\s*" + quoted_path],
        "php": [r"\bfile_put_contents\(\s*" + quoted_path, r"\bfopen\(\s*" + quoted_path + r"\s*,\s*['\"][rbt]*[waxc+]"],
        "ruby": [r"\bFile\.write\(\s*" + quoted_path, r"\bFile\.open\(\s*" + quoted_path + r"\s*,\s*['\"][rbt]*[wa+]"],
        "perl": [
            r"\bopen\s*\(?\s*(?:my\s+)?[\w$]+\s*,\s*(['\"])\+?>{1,2}\s*(?P<path>[^'\"]+)\1",
            r"\bopen\s*\(?\s*(?:my\s+)?[\w$]+\s*,\s*['\"]\+?>{1,2}['\"]\s*,\s*" + quoted_path,
        ],
    }

    found_paths = [found.group("path") for pattern in writes.get(family, []) for found in re.finditer(pattern, code)]

    return [path for path in found_paths if "://" not in path and not path.startswith("&") and path.strip() != "-"]


def interpreter_targets(command: shell.SimpleCommand, spec: Interpreter, bodies: list[str], feed: Feed) -> list[str]:
    words = [word for word in shell.without_redirects(command)[1:] if word != shell.HEREDOC_WORD]
    arguments = shell.parse_arguments(words, spec.options_with_values, spec.attached_options, True)
    inline_code = [value for option in sorted(spec.code_options) for value in arguments.values.get(option, [])]
    runs_script = bool(spec.script_options & arguments.flags) or arguments.operands[:1] not in ([], ["-"])
    here_strings = [target for operator, target in shell.redirects(command) if operator == "<<<"]
    stdin_code = [] if inline_code or runs_script else [*bodies, *here_strings, feed.text]

    return code_targets(spec.family, "\n".join(inline_code + stdin_code))


def is_in_place_editor(words: list[str]) -> bool:
    spec = interpreter(os.path.basename(words[0])) if words else None

    if not spec or spec.family not in ("perl", "ruby"):
        return False

    return "-i" in shell.parse_arguments(words[1:], spec.options_with_values, spec.attached_options, True).flags


def edits_in_place(command: shell.SimpleCommand) -> bool:
    if command.name != "find":
        return is_in_place_editor(command.words)

    actions = [index + 1 for index, word in enumerate(command.words) if word in ("-exec", "-execdir", "-ok", "-okdir")]

    return any(is_in_place_editor(command.words[start:]) for start in actions)


def heredoc_targets(command: shell.SimpleCommand, fed_by_heredoc: bool) -> list[str]:
    words = shell.without_redirects(command)
    writer = os.path.basename(words[0]) if words else ""

    if not fed_by_heredoc or writer not in ("cat", "tee"):
        return []

    redirected = [target for operator, target in shell.redirects(command) if operator in (">", ">>", ">|")]
    teed = [word for word in words[1:] if not word.startswith("-") and word != shell.HEREDOC_WORD] if writer == "tee" else []

    return redirected + teed


def is_project_file(command: shell.SimpleCommand, path: str) -> bool:
    resolved = shell.resolve(command.directory, path, command.variables) if path.strip() else None

    if not resolved:
        return False

    folder = os.path.dirname(os.path.abspath(resolved))

    while not os.path.isdir(folder) and folder != os.path.dirname(folder):
        folder = os.path.dirname(folder)

    return bool(repository.toplevel(folder))


def output_feed(command: shell.SimpleCommand, bodies: list[str]) -> Feed:
    if command.name == "cat" and bodies:
        return Feed("\n".join(bodies), True)

    if command.name in ("echo", "printf"):
        return Feed(" ".join(shell.without_redirects(command)[1:]))

    return Feed()


def edits_through_shell(script: str, directory: str | None) -> bool:
    remaining_bodies = shell.heredoc_bodies(script)
    feed = Feed()

    for command in shell.commands(script, directory):
        heredoc_count = sum(word.count(shell.HEREDOC_WORD) for word in command.words)
        bodies, remaining_bodies = remaining_bodies[:heredoc_count], remaining_bodies[heredoc_count:]
        piped = feed if command.follows_pipe else Feed()
        spec = interpreter(command.name)
        targets = heredoc_targets(command, bool(bodies) or piped.from_heredoc)
        targets += interpreter_targets(command, spec, bodies, piped) if spec else []
        inline_script = shell.inline_script(command)

        if edits_in_place(command) or any(is_project_file(command, target) for target in targets):
            return True

        if inline_script and edits_through_shell(inline_script, command.directory):
            return True

        feed = output_feed(command, bodies)

    return False


def main(arguments: list[str]) -> int:
    hook_event = event.read_event()

    if edits_through_shell(event.command(hook_event), event.working_directory(hook_event)):
        event.deny("Change files in a repository with Edit or Write, not a heredoc or a script handed to an interpreter. Write a script file first when you need one.")

    return 0
