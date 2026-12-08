from __future__ import annotations

import fnmatch
import functools
import os
import pathlib
import re
import subprocess
import sys
from collections import defaultdict

SLASH_COMMENT_FILES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue")
HASH_COMMENT_FILES = (".sh", ".bash", ".zsh", ".yml", ".yaml", ".py", ".toml")
SHELL_FILES = (".sh", ".bash", ".zsh")
SINGLE_LINE_STRING = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'")
TEMPLATE_LITERAL = re.compile(r"`(?:\\.|[^`\\])*`")
TRIPLE_QUOTED_STRING = re.compile(r"\"\"\"(?:\\.|.)*?\"\"\"|'''(?:\\.|.)*?'''", re.DOTALL)
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.DOTALL)
SLASH_COMMENT = re.compile(r"(?<!:)//|/\*|<!--")
HASH_COMMENT = re.compile(r"(?:^|\s)#(?![!{])")
TOOL_DIRECTIVES = (
    "eslint",
    "@ts-",
    "prettier-ignore",
    "istanbul",
    "@vite-ignore",
    "/ <reference",
    "shellcheck",
    "yaml-language-server",
    "noqa",
    "type:",
    "pragma",
    "fmt:",
)
IF_STATEMENT = re.compile(r"^\s*(?:\}\s*else\s+)?if\s*\(")
SCREAMING_CONSTANT = re.compile(r"^\s*(?:export\s+)?const\s+[A-Z][A-Z0-9_]+\s*[=:]")
CAMEL_CASE_CONSTANTS_SETTING = "camel-case-constants"
STRICT_MODE_SHELL_FILES = (".sh", ".bash")
STRICT_MODE = re.compile(r"^\s*set\s+-(?=[A-Za-z]*e)(?=[A-Za-z]*u)[A-Za-z]*(?:o|\s+-o)\s+pipefail\b", re.MULTILINE)
TERNARY_LOOKALIKE = re.compile(r"\?\?=?|\?\.|\?(?=:)|(?<=[\w\])])\?(?=\()")
TYPE_ALIAS = re.compile(r"^\s*(?:export\s+)?type\s+\w")
REGEX_LITERAL = re.compile(r"(?<=[(,=:\[!&|?{};])\s*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n])+/[a-z]*")
BOUND_ATTRIBUTE_VALUE = re.compile(r"\s(?::|@|v-[\w-]+:?)[\w.:-]*=\"([^\"]*)\"")


@functools.lru_cache(maxsize=None)
def repository_settings(setting: str) -> tuple[str, ...]:
    config_home = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config"))
    settings_path = config_home / "agents" / "style-check"

    try:
        settings_lines = settings_path.read_text().splitlines()
    except OSError:
        return ()

    return tuple(parts[1] for parts in (line.split() for line in settings_lines) if len(parts) == 2 and parts[0] == setting)


def added_line_numbers() -> dict[str, set[int]]:
    numbers: dict[str, set[int]] = defaultdict(set)
    listing_path = os.environ.get("ADDED_LINES", "")

    if not listing_path:
        return numbers

    with open(listing_path) as listing:
        for entry in listing.read().splitlines():
            path, _, number = entry.rpartition(":")

            if path and number.isdigit():
                numbers[path].add(int(number))

    return numbers


def blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def heredoc_body_only(match: re.Match[str]) -> str:
    opening_line, body = match.group(0).split("\n", 1)

    return opening_line + "\n" + re.sub(r"[^\n]", " ", body)


def code_view(path: str, source: str) -> str:
    if path.endswith(SLASH_COMMENT_FILES):
        source = TEMPLATE_LITERAL.sub(blank, source)

    if path.endswith(".py"):
        source = TRIPLE_QUOTED_STRING.sub(blank, source)

    if path.endswith(SHELL_FILES):
        source = HEREDOC.sub(heredoc_body_only, source)

    return SINGLE_LINE_STRING.sub(blank, source)


def comment_text(path: str, code: str, line: str, number: int) -> str | None:
    if path.endswith(SLASH_COMMENT_FILES):
        marker = SLASH_COMMENT.search(code)
    elif path.endswith(HASH_COMMENT_FILES) and not (number == 1 and line.startswith("#!")):
        marker = HASH_COMMENT.search(code)
    else:
        marker = None

    return line[marker.end() :].strip() if marker else None


def is_comment(path: str, code: str, line: str, number: int) -> bool:
    text = comment_text(path, code, line, number)

    return text is not None and not text.startswith(TOOL_DIRECTIVES)


def braceless_if(code: str) -> bool:
    opening = IF_STATEMENT.match(code)

    if not opening:
        return False

    depth = 0

    for position in range(opening.end() - 1, len(code)):
        depth += (code[position] == "(") - (code[position] == ")")

        if depth == 0:
            rest = SLASH_COMMENT.split(code[position + 1 :], maxsplit=1)[0].strip()

            return bool(rest) and not rest.startswith("{")

    return False


def ternary_count(expression: str) -> int:
    plain = TERNARY_LOOKALIKE.sub("", REGEX_LITERAL.sub("", expression))

    return min(plain.count("?"), plain.count(":"))


def has_several_ternaries(path: str, code: str, line: str) -> bool:
    if TYPE_ALIAS.match(code):
        return False

    bound_values = BOUND_ATTRIBUTE_VALUE.findall(line) if path.endswith(".vue") else []
    expressions = [code] + [SINGLE_LINE_STRING.sub(blank, value) for value in bound_values]

    return any(ternary_count(expression) > 1 for expression in expressions)


def line_findings(path: str, code: str, line: str, number: int, camel_case_constants: bool) -> list[str]:
    is_script = path.endswith(SLASH_COMMENT_FILES)
    findings = [
        "comment (none on new code unless asked for)" if is_comment(path, code, line, number) else "",
        "if without braces" if is_script and braceless_if(code) else "",
        "SCREAMING_SNAKE_CASE constant (use camelCase)" if is_script and camel_case_constants and SCREAMING_CONSTANT.match(code) else "",
        "more than one ternary on a line (use a guard, a lookup or a named variable)" if is_script and has_several_ternaries(path, code, line) else "",
        "SFC <style> block (use utilities or design-system components)" if path.endswith(".vue") and line.lstrip().startswith("<style") else "",
    ]

    return [f"{path}:{number} {finding}: {line.strip()[:100]}" for finding in findings if finding]


def is_tracked(path: str) -> bool:
    directory, name = os.path.split(os.path.abspath(path))

    try:
        listing = subprocess.run(["git", "-C", directory, "ls-files", "--error-unmatch", "--", name], capture_output=True, check=False)
    except OSError:
        return True

    return listing.returncode == 0


def is_new_file(path: str, lines: list[str], numbers: set[int]) -> bool:
    is_whole_file_added = bool(lines) and all(number in numbers for number, line in enumerate(lines, start=1) if line.strip())

    return is_whole_file_added and not is_tracked(path)


def template_order_findings(path: str, lines: list[str]) -> list[str]:
    template = next((number for number, line in enumerate(lines, start=1) if line.startswith("<template")), 0)
    script = next((number for number, line in enumerate(lines, start=1) if line.startswith("<script")), 0)

    return [f"{path}:{template} template before script (put <script setup> first)"] if 0 < template < script else []


def new_file_findings(path: str, source: str, lines: list[str], numbers: set[int]) -> list[str]:
    if not path.endswith((".vue",) + STRICT_MODE_SHELL_FILES) or not is_new_file(path, lines, numbers):
        return []

    is_loose_shell = path.endswith(STRICT_MODE_SHELL_FILES) and not STRICT_MODE.search(source)
    findings = [
        *template_order_findings(path, lines),
        f"{path}:1 new shell script without set -euo pipefail" if is_loose_shell else "",
    ]

    return [finding for finding in findings if finding]


@functools.lru_cache(maxsize=None)
def repository_name(directory: str) -> str:
    try:
        remote = subprocess.run(["git", "-C", directory, "remote", "get-url", "origin"], capture_output=True, text=True, check=False)
    except OSError:
        return ""

    return os.path.basename(remote.stdout.strip().rstrip("/")).removesuffix(".git")


def file_findings(path: str, numbers: set[int]) -> list[str]:
    try:
        with open(path, errors="replace") as source_file:
            source = source_file.read()
    except OSError:
        return []

    lines = source.splitlines()
    code_lines = code_view(path, source).splitlines()
    name = repository_name(os.path.dirname(os.path.abspath(path)))
    camel_case_constants = any(fnmatch.fnmatch(name, pattern) for pattern in repository_settings(CAMEL_CASE_CONSTANTS_SETTING))

    return new_file_findings(path, source, lines, numbers) + [
        finding
        for number in sorted(numbers)
        if number <= len(lines)
        for finding in line_findings(path, code_lines[number - 1], lines[number - 1], number, camel_case_constants)
    ]


def main() -> int:
    numbers = added_line_numbers()
    findings = [finding for path in sys.argv[1:] for finding in file_findings(path, numbers.get(path, set()))]

    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:15]))

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
