from __future__ import annotations

import bisect
import importlib
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

CHECKS_DIRECTORY = Path(__file__).resolve().parent
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(CHECKS_DIRECTORY))
check_support = importlib.import_module("check_support")
MAXIMUM_CONTROL_DEPTH = 3
MAXIMUM_FUNCTION_LINES = 50
EXCERPT_LENGTH = 100
TAB_WIDTH = 4
SMALL_LITERALS = {"0", "1", "2"}
BRACE_FILES = (
    ".php",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".vue",
    ".rs",
    ".go",
    ".swift",
    ".kt",
    ".kts",
    ".java",
    ".cs",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".cxx",
    ".hpp",
    ".hh",
    ".m",
    ".mm",
    ".scala",
    ".dart",
    ".groovy",
    ".zig",
)
INDENT_FILES = (".py",)
KEYWORD_FILES = (".sh", ".bash", ".zsh", ".rb", ".rake")
CONTROL_WORDS = {"if", "else", "elseif", "for", "foreach", "while", "do", "switch", "match", "try", "catch", "finally", "loop", "select", "when", "guard", "unless", "until"}
CONTINUATION_WORDS = {"else", "elseif", "catch", "finally"}
CONTAINER_WORDS = {"class", "interface", "trait", "enum", "struct", "impl", "namespace", "object", "module", "type", "extension", "protocol", "union"}
EXPRESSION_CONTROL = re.compile(r"(?:=|=>|return|\()\s*(match|switch|when)\b")
FUNCTION_KEYWORD = re.compile(r"\b(function|fn|func|fun)\b")
FUNCTION_TAIL = re.compile(r"\)\s*(?:(?::|->)\s*[^{};=]+?)?\s*(?:throws\s+[\w.,\s]+)?$")
CASE_LABEL = re.compile(r"\s*(?:(?:case\b[^:]*|default)\s*:(?!:)\s*)+")
ELSE_AFTER_BRACE =re.compile(r"\}\s*(else\b|elseif\b)")
EXIT_STATEMENT = re.compile(r"^(return|throw|continue|break|exit|die|panic!?|raise)\b")
CONTINUATION_START = re.compile(r"^(->|\?->|\.|\?\.|&&|\|\||\?\?|\+|-|\*|/|:|\?)")
CONTINUED_LINE_ENDINGS = ("&&", "||", ",", "(", "[", "+", "-", "*", "/", "=", ".", "?", "??", "->", "=>", "|", "&")
SLASH_COMMENT = re.compile(r"(?<!:)//[^\n]*")
BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
MARKUP_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
HASH_COMMENT = re.compile(r"(?:^|(?<=\s))#(?![!{\[])[^\n]*")
VUE_SCRIPT = re.compile(r"(<script\b[^>]*>)(.*?)(</script>)", re.DOTALL)
NUMBER = re.compile(r"(?<![\w.$#@])\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.])")
NAMING_BEFORE = re.compile(r"(?:(?<![=!<>])=|:=|=>|\bcase)\s*-?\s*$")
ARRAY_KEY_AFTER = re.compile(r"\s*=>")
DATA_ROW = re.compile(r"^[\s\d.,_+\-\[\](){}]*$")
KEY_BEFORE_COLON =re.compile(r"(?:[A-Za-z_$][\w$]*|[\"'`])\s*:\s*-?\s*$")
CONSTANT_DEFINITION = re.compile(
    r"^\s*(?:(?:export|public|private|protected|final|static|pub|readonly)\s+)*(?:const|define\(|static\s+final|enum)\b|^[A-Z][A-Z0-9_]*\s*(?::[^=]+)?="
)
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|specs)/|\.(test|spec)\.\w+$|Test\.php$|_test\.\w+$|(^|/)test_[^/]*\.py$")
CONFIG_PATH = re.compile(r"(^|/)(config|migrations|database|fixtures|seeders|factories)/|\.config\.\w+$")
PYTHON_CONTROL = re.compile(r"^(if|for|while|try|match|async\s+for|async\s+with)\b")
PYTHON_SIBLING = re.compile(r"^(elif|else|except|finally)\b")
PYTHON_BLOCK = re.compile(r"^(def|async\s+def|class|with|case)\b")
PYTHON_EXIT = re.compile(r"^(return|raise|continue|break)\b|^(sys\.)?exit\(")
KEYWORD_ELSE = re.compile(r"^(else|elif|elsif)\b")
KEYWORD_IF = re.compile(r"^(if|unless)\b")
KEYWORD_EXIT = re.compile(r"^(return|exit|continue|break|raise|next)\b")
SHELL_FUNCTION = re.compile(r"^(\s*)(?:function\s+)?[\w:.-]+\s*\(\)\s*\{\s*$")
RUBY_FUNCTION = re.compile(r"^(\s*)def\s")


class Block:
    def __init__(self, kind: str, header_line: int, opening: int) -> None:
        self.kind = kind
        self.header_line = header_line
        self.opening = opening
        self.earlier_branches_exit = True
        self.is_flagged_deep = False


blank = check_support.blank


def vue_script_only(source: str) -> str:
    kept = []
    position = 0

    for script in VUE_SCRIPT.finditer(source):
        kept.append(check_support.blanked(source[position : script.start(2)]))
        kept.append(script.group(2))
        position = script.end(2)

    kept.append(check_support.blanked(source[position:]))

    return "".join(kept)


def code_view(path: str, source: str, script_check: ModuleType, php_check: ModuleType) -> str:
    if path.endswith(".php"):
        return php_check.code_only(php_check.HEREDOC.sub(blank, source))

    if path.endswith(".vue"):
        source = vue_script_only(source)

    code = script_check.code_view(path, source)

    if path.endswith(INDENT_FILES + KEYWORD_FILES):
        return HASH_COMMENT.sub(blank, code)

    return SLASH_COMMENT.sub(blank, MARKUP_COMMENT.sub(blank, BLOCK_COMMENT.sub(blank, code)))


def line_number_at(line_starts: list[int], offset: int) -> int:
    return bisect.bisect_right(line_starts, offset)


def statement_start(raw: str) -> int:
    lines = raw.split("\n")
    first = len(lines) - 1

    while first > 0:
        suffix = "\n".join(lines[first:]).strip()
        is_balanced = sum(suffix.count(opening) for opening in "([") >= sum(suffix.count(closing) for closing in ")]")
        previous_line = lines[first - 1].rstrip()
        is_continued = CONTINUATION_START.match(suffix) or (previous_line.endswith(CONTINUED_LINE_ENDINGS) and not previous_line.endswith(("++", "--")))

        if suffix and is_balanced and not is_continued:
            break

        first -= 1

    return sum(len(line) + 1 for line in lines[:first])


def header_of(code: str, opening: int) -> tuple[str, int]:
    boundary = max(code.rfind(";", 0, opening), code.rfind("{", 0, opening), code.rfind("}", 0, opening))
    boundary += statement_start(code[boundary + 1 : opening])
    raw = code[boundary + 1 : opening]
    label = CASE_LABEL.match(raw)
    label_end = label.end() if label else 0
    start = boundary + 1 + label_end + len(raw[label_end:]) - len(raw[label_end:].lstrip())

    return " ".join(raw[label_end:].split()), start


def block_kind(header: str) -> str:
    first_word = re.match(r"[A-Za-z_]+", header)
    word = first_word.group(0) if first_word else ""

    if word in CONTROL_WORDS or EXPRESSION_CONTROL.search(header):
        return "continuation" if word in CONTINUATION_WORDS else "control"

    if word in CONTAINER_WORDS:
        return "container"

    if FUNCTION_KEYWORD.search(header) or header.endswith("=>") or FUNCTION_TAIL.search(header):
        return "function"

    return "other"


def last_statement(body: str) -> str:
    text = body.rstrip()
    text = text[:-1] if text.endswith(";") else text
    depth = 0
    position = len(text)

    while position > 0:
        position -= 1
        character = text[position]
        candidate = text[position + 1 :].strip()

        if depth == 0 and character in ";}":
            return candidate

        if depth == 0 and character == "\n" and candidate and not CONTINUATION_START.match(candidate):
            return candidate

        depth += (character in ")]}") - (character in "([{")

        if depth < 0:
            return ""

    return text.strip()


def is_exit_branch(code: str, opening: int, closing: int) -> bool:
    return bool(EXIT_STATEMENT.match(last_statement(code[opening + 1 : closing])))


def brace_findings(path: str, code: str, lines: list[str], numbers: set[int]) -> list[str]:
    line_starts = [0] + [match.end() for match in re.finditer("\n", code)]
    stack: list[Block] = []
    findings = []
    earlier_branches_exit = False

    for position, character in enumerate(code):
        if character == "{":
            header, header_start = header_of(code, position)
            kind = block_kind(header)
            header_line = line_number_at(line_starts, header_start)
            block = Block(kind, header_line, position)
            block.earlier_branches_exit = earlier_branches_exit if header.startswith(("else", "elseif")) else True
            earlier_branches_exit = False
            depth = 1 + sum(open_block.kind in ("control", "continuation") for open_block in stack)
            is_inside_flagged = any(open_block.is_flagged_deep for open_block in stack)
            stack.append(block)

            if kind == "control" and depth > MAXIMUM_CONTROL_DEPTH and header_line in numbers and not is_inside_flagged:
                block.is_flagged_deep = True
                findings.append(depth_finding(path, header_line, lines, depth))
        elif character == "}" and stack:
            block = stack.pop()
            closing_line = line_number_at(line_starts, position)
            branch_findings, earlier_branches_exit = else_findings(path, code, lines, numbers, block, position, closing_line)
            findings += branch_findings

            if block.kind == "function":
                findings += length_findings(path, lines, numbers, block.header_line, closing_line)

    return findings


def else_findings(path: str, code: str, lines: list[str], numbers: set[int], block: Block, closing: int, closing_line: int) -> tuple[list[str], bool]:
    after_else = ELSE_AFTER_BRACE.match(code, closing)

    if not after_else or block.kind not in ("control", "continuation"):
        return [], False

    branches_exit = block.earlier_branches_exit and is_exit_branch(code, block.opening, closing)
    else_line = closing_line + code.count("\n", closing, after_else.start(1))

    if not branches_exit or else_line not in numbers:
        return [], branches_exit

    return [finding(path, else_line, lines, "else after an early exit (drop the else and dedent its body)")], branches_exit


def length_findings(path: str, lines: list[str], numbers: set[int], first: int, last: int) -> list[str]:
    length = last - first + 1
    added_inside = sum(first <= number <= last for number in numbers)

    if length <= MAXIMUM_FUNCTION_LINES or not added_inside or length - added_inside > MAXIMUM_FUNCTION_LINES:
        return []

    return [finding(path, first, lines, f"function of {length} lines, more than {MAXIMUM_FUNCTION_LINES} (split it into named steps)")]


def depth_finding(path: str, number: int, lines: list[str], depth: int) -> str:
    return finding(path, number, lines, f"nested {depth} control levels deep, more than {MAXIMUM_CONTROL_DEPTH} (return early or extract a function)")


def finding(path: str, number: int, lines: list[str], rule: str) -> str:
    text = lines[number - 1].strip()[:EXCERPT_LENGTH] if number <= len(lines) else ""

    return f"{path}:{number} {rule}: {text}"


def indent_of(line: str) -> int:
    expanded = line.expandtabs(TAB_WIDTH)

    return len(expanded) - len(expanded.lstrip())


def logical_starts(code_lines: list[str]) -> list[int]:
    starts = []
    depth = 0

    for index, line in enumerate(code_lines):
        is_continued = index > 0 and code_lines[index - 1].rstrip().endswith("\\")

        if depth == 0 and line.strip() and not is_continued:
            starts.append(index)

        depth = max(0, depth + sum(line.count(opening) for opening in "([{") - sum(line.count(closing) for closing in ")]}"))

    return starts


def python_findings(path: str, code_lines: list[str], lines: list[str], numbers: set[int]) -> list[str]:
    starts = logical_starts(code_lines)
    statements = [(index + 1, indent_of(code_lines[index]), code_lines[index].strip()) for index in starts]
    stack: list[tuple[int, str]] = []
    findings = []

    for position, (number, indent, text) in enumerate(statements):
        while stack and stack[-1][0] >= indent:
            stack.pop()

        if PYTHON_SIBLING.match(text) and text.endswith(":"):
            findings += python_else_findings(path, lines, numbers, statements, position)
            stack.append((indent, "control"))
        elif PYTHON_CONTROL.match(text) and text.endswith(":"):
            depth = 1 + sum(kind in ("control", "flagged") for _indent, kind in stack)
            is_flagged = depth > MAXIMUM_CONTROL_DEPTH and number in numbers and all(kind != "flagged" for _indent, kind in stack)
            stack.append((indent, "flagged" if is_flagged else "control"))

            if is_flagged:
                findings.append(depth_finding(path, number, lines, depth))
        elif PYTHON_BLOCK.match(text) and text.endswith(":"):
            stack.append((indent, "block"))

        if re.match(r"^(async\s+)?def\b", text):
            findings += length_findings(path, lines, numbers, number, python_block_end(statements, position, code_lines))

    return findings


def python_block_end(statements: list[tuple[int, int, str]], position: int, code_lines: list[str]) -> int:
    indent = statements[position][1]
    following = [statement for statement in statements[position + 1 :] if statement[1] <= indent]
    next_start = following[0][0] if following else len(code_lines) + 1
    last = next_start - 1

    while last > statements[position][0] and not code_lines[last - 1].strip():
        last -= 1

    return last


def python_else_findings(path: str, lines: list[str], numbers: set[int], statements: list[tuple[int, int, str]], position: int) -> list[str]:
    number, indent, text = statements[position]

    if not text.startswith(("else", "elif")) or number not in numbers:
        return []

    branch_end = position

    for header in range(position - 1, -1, -1):
        if statements[header][1] > indent:
            continue

        if statements[header][1] < indent or not re.match(r"^(if|elif)\b", statements[header][2]):
            return []

        if not python_branch_exits(statements[header + 1 : branch_end]):
            return []

        if statements[header][2].startswith("if"):
            return [finding(path, number, lines, "else after an early exit (drop the else and dedent its body)")]

        branch_end = header

    return []


def python_branch_exits(body: list[tuple[int, int, str]]) -> bool:
    body_indent = min((statement[1] for statement in body), default=0)
    top_level = [statement for statement in body if statement[1] == body_indent and not statement[2].startswith((")", "]", "}"))]

    return bool(top_level) and bool(PYTHON_EXIT.match(top_level[-1][2]))


def keyword_findings(path: str, code_lines: list[str], lines: list[str], numbers: set[int]) -> list[str]:
    findings = []
    previous_text, previous_indent = "", 0
    branches_exit: dict[int, bool] = {}

    for index, line in enumerate(code_lines):
        text = line.strip()

        if not text:
            continue

        number = index + 1
        indent = indent_of(line)

        if KEYWORD_IF.match(text):
            branches_exit[indent] = True
        elif KEYWORD_ELSE.match(text):
            branch_exits = bool(KEYWORD_EXIT.match(previous_text)) and previous_indent > indent
            branches_exit[indent] = branches_exit.get(indent, False) and branch_exits

            if branches_exit[indent] and number in numbers:
                findings.append(finding(path, number, lines, "else after an early exit (drop the else and dedent its body)"))

        previous_text, previous_indent = text, indent

    return findings + keyword_function_findings(path, code_lines, lines, numbers)


def keyword_function_findings(path: str, code_lines: list[str], lines: list[str], numbers: set[int]) -> list[str]:
    opening = SHELL_FUNCTION if path.endswith((".sh", ".bash", ".zsh")) else RUBY_FUNCTION
    closing_word = "}" if opening is SHELL_FUNCTION else "end"
    findings = []

    for index, line in enumerate(code_lines):
        header = opening.match(line)

        if not header:
            continue

        indent = header.group(1)
        closing = next((later for later in range(index + 1, len(code_lines)) if code_lines[later].rstrip() == indent + closing_word), -1)

        if closing != -1:
            findings += length_findings(path, lines, numbers, index + 1, closing + 1)

    return findings


def is_literal_named(original: str, code: str, start: int) -> bool:
    before = code[:start]

    if NAMING_BEFORE.search(before):
        return True

    colon = re.search(r":\s*-?\s*$", before)

    return bool(colon) and bool(KEY_BEFORE_COLON.search(original[: colon.end()]))


def literal_findings(path: str, code_lines: list[str], lines: list[str], numbers: set[int]) -> list[str]:
    if TEST_PATH.search(path) or CONFIG_PATH.search(path) or not path.endswith(BRACE_FILES + INDENT_FILES):
        return []

    findings = []

    for number in sorted(numbers):
        if number > len(code_lines) or CONSTANT_DEFINITION.match(code_lines[number - 1]) or DATA_ROW.match(code_lines[number - 1]):
            continue

        code = code_lines[number - 1]
        original = lines[number - 1]
        unnamed = [
            literal.group(0)
            for literal in NUMBER.finditer(code)
            if literal.group(0) not in SMALL_LITERALS and not is_literal_named(original, code, literal.start()) and not ARRAY_KEY_AFTER.match(code, literal.end())
        ]

        if unnamed:
            findings.append(finding(path, number, lines, f"unnamed literal {unnamed[0]} (name it with a local variable)"))

    return findings


def defined_constant(path: str, code_line: str) -> str:
    if path.endswith(".php"):
        definition = re.match(r"^\s*(?:(?:public|private|protected|final)\s+)*const\s+(?:\??[\w\\|]+\s+)?([A-Z][A-Z0-9_]+)\s*=", code_line)
    elif path.endswith(".py"):
        definition = re.match(r"^([A-Z][A-Z0-9_]+)\s*(?::[^=]+)?=(?!=)", code_line)
    else:
        definition = re.match(r"^(?:export\s+)?const\s+([A-Z][A-Z0-9_]+)\b", code_line)

    return definition.group(1) if definition else ""


def git_output(folder: str, arguments: list[str], quiet_exit_codes: tuple[int, ...] = (0,)) -> str | None:
    timeout_seconds = 5

    try:
        result = subprocess.run(["git", "-C", folder, *arguments], capture_output=True, text=True, timeout=timeout_seconds, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None

    return result.stdout if result.returncode in quiet_exit_codes else None


def used_in_other_files(path: str, name: str) -> bool:
    folder = os.path.dirname(os.path.abspath(path))
    top = git_output(folder, ["rev-parse", "--show-toplevel"])
    listed = git_output(folder, ["grep", "--untracked", "--full-name", "-l", "-w", "-e", name, "--", ":/"], (0, 1))

    if top is None or listed is None:
        return True

    own_file = os.path.realpath(path)

    return any(os.path.realpath(os.path.join(top.strip(), file)) != own_file for file in listed.splitlines())


def defined_before_branch(path: str, name: str) -> bool:
    folder = os.path.dirname(os.path.abspath(path))
    head_commit = git_output(folder, ["rev-parse", "--verify", "-q", "HEAD"])
    base = next((found.strip() for ref in ("origin/HEAD", "origin/main", "origin/master") if (found := git_output(folder, ["merge-base", ref, "HEAD"]))), "HEAD")

    if not head_commit:
        return False

    earlier = git_output(folder, ["grep", "-l", "-w", "-e", name, base, "--", ":/"], (0, 1))

    return earlier is None or bool(earlier.strip())


def in_python_function(code_lines: list[str], index: int) -> bool:
    indent = indent_of(code_lines[index])

    for earlier in range(index - 1, -1, -1):
        line = code_lines[earlier]

        if not line.strip() or indent_of(line) >= indent:
            continue

        if re.match(r"\s*(?:async\s+)?def\b", line):
            header_end = next((later for later in range(earlier, index) if code_lines[later].rstrip().endswith(":")), index)

            return index > header_end

        indent = indent_of(line)

    return False


def in_brace_function(path: str, code: str, offset: int) -> bool:
    openings = []

    for position, character in enumerate(code[:offset]):
        if character == "{":
            openings.append(position)
        elif character == "}" and openings:
            openings.pop()

    return in_arrow_body(path, code, offset) or any(block_kind(header_of(code, opening)[0]) == "function" for opening in openings)


def in_arrow_body(path: str, code: str, offset: int) -> bool:
    statement_start = max(code.rfind(";", 0, offset), code.rfind("{", 0, offset), code.rfind("}", 0, offset))
    statement = code[statement_start + 1 : offset]
    php_arrow = r"\bfn\s*\([^()]*\)\s*(?::\s*[^=]+?)?\s*=>"
    script_arrow = r"\)\s*(?::\s*[^=;{}()]+)?\s*=>|(?<![\w$.'\"])[A-Za-z_][\w$]*\s*=>"
    arrow = php_arrow if path.endswith(".php") else script_arrow

    return any(reaches_end(statement[found.end() :]) for found in re.finditer(arrow, statement))


def reaches_end(body: str) -> bool:
    depth = 0

    for character in body:
        if character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1

        if depth < 0 or (character == "," and depth == 0):
            return False

    return True


def is_mutable_state(name: str, definition_line: str, code: str) -> bool:
    empty_container = r"=\s*(?:\[\s*\]|\{\s*\}|(?:set|dict|list|deque|defaultdict|OrderedDict|Counter|new\s+(?:Map|Set|WeakMap|Array))\([^)]*\))\s*;?\s*$"
    mutation = (
        r"(?<![\w$.])" + name + r"\s*(?:\.(?:append|add|update|setdefault|pop|clear|extend|insert|remove|discard|push|set|delete)\("
        r"|\[[^\]\n]*\]\s*=(?!=))|\b(?:global|del)\s+[\w\s,]*\b" + name + r"\b"
    )

    return bool(re.search(empty_container, definition_line) or re.search(mutation, code))


def without_comments(path: str, source: str) -> str:
    if path.endswith(".py"):
        return HASH_COMMENT.sub(blank, source)

    return SLASH_COMMENT.sub(blank, BLOCK_COMMENT.sub(blank, source))


def single_use_constant_findings(path: str, source: str, code: str, lines: list[str], numbers: set[int]) -> list[str]:
    checked_files = (".py", ".php", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")

    if CONFIG_PATH.search(path) or not path.endswith(checked_files):
        return []

    code_lines = code.splitlines()
    line_starts = [0, *(match.end() for match in re.finditer(r"\n", code))]
    commentless = without_comments(path, source)
    findings = []

    for number in sorted(numbers):
        name = defined_constant(path, code_lines[number - 1]) if number <= len(code_lines) else ""
        use_pattern = r"(?<![\w$])(?<!(?<!\.\.)\.)" + name + r"(?![\w$])"
        uses = [use.start() for use in re.finditer(use_pattern, commentless) if line_number_at(line_starts, use.start()) != number] if name else []

        if len(uses) != 1 or is_mutable_state(name, code_lines[number - 1], code):
            continue

        use_index = line_number_at(line_starts, uses[0]) - 1
        in_function = in_python_function(code_lines, use_index) if path.endswith(".py") else in_brace_function(path, code, uses[0])

        if in_function and not used_in_other_files(path, name) and not defined_before_branch(path, name):
            findings.append(finding(path, number, lines, f"constant {name} is used once (name it with a local variable where it is used)"))

    return findings


def file_findings(path: str, numbers: set[int]) -> list[str]:
    if not numbers or not path.endswith(BRACE_FILES + INDENT_FILES + KEYWORD_FILES):
        return []

    try:
        source = Path(path).read_text(errors="replace")
    except OSError:
        return []

    script_check = check_support.load_check("script-style-check")
    php_check = check_support.load_check("php-style-check")

    if path.endswith(script_check.OTHER_CODE_FILES) and script_check.is_generated(path, source.splitlines()):
        return []

    lines = source.splitlines()
    code = code_view(path, source, script_check, php_check)
    code_lines = code.splitlines()

    if path.endswith(BRACE_FILES):
        structure = brace_findings(path, code, lines, numbers)
    elif path.endswith(INDENT_FILES):
        structure = python_findings(path, code_lines, lines, numbers)
    else:
        structure = keyword_findings(path, code_lines, lines, numbers)

    return structure + literal_findings(path, code_lines, lines, numbers) + single_use_constant_findings(path, source, code, lines, numbers)


def main() -> int:
    numbers = check_support.added_line_numbers()

    return check_support.report([finding for path in sys.argv[1:] for finding in file_findings(path, numbers.get(path, set()))])


if __name__ == "__main__":
    sys.exit(main())
