from __future__ import annotations

import os
import re
import subprocess
import sys
from collections import defaultdict

ANNOTATION = r"@(param|var|return|phpstan|psalm|template|extends|implements|use|mixin|property|method|throws)\b"
LINE_COMMENT = re.compile(r"^\s*(//|#(?!\[)|/\*(?!\*))")
DOCBLOCK_LINE = re.compile(r"^\s*(/\*\*|\*/|\*)\s*(" + ANNOTATION + r"|\*/|$)")
DOCBLOCK_ANNOTATION = re.compile(r"^\s*(/\*\*|\*)\s*" + ANNOTATION)
DOCBLOCK_BLANK = re.compile(r"^\s*(/\*\*|\*/|\*)\s*$")
HEREDOC = re.compile(r"<<<\s*(['\"]?)(\w+)\1[ \t]*\n.*?\n[ \t]*\2\b", re.DOTALL)
CHAINED_LINKS = re.compile(r"->\w+\((?:[^()]|\([^()]*\))*\)->")
PROPERTY_THEN_CALL = re.compile(r"(?:\$\w+|\))(?:\??->\w+){2,}\s*\(")
NEW_AFTER_COMMA = re.compile(r",\s*new\s")
NEW_KEYWORD = re.compile(r"\bnew\s")
SOLE_SIMPLE_NEW = re.compile(r"\(\s*new\s+[\w\\]+(?:\(\s*[\w$:>'\".-]*\s*\))?\s*\)")
TOKEN_BEFORE_PAREN = re.compile(r"([\w\\]+|[)\]])\s*$")
NON_CALL_KEYWORDS = {
    "and",
    "array",
    "case",
    "catch",
    "clone",
    "echo",
    "else",
    "elseif",
    "fn",
    "for",
    "foreach",
    "function",
    "if",
    "include",
    "instanceof",
    "list",
    "match",
    "new",
    "or",
    "print",
    "require",
    "return",
    "switch",
    "throw",
    "use",
    "while",
    "xor",
    "yield",
}
CONTROL_BLOCK = re.compile(r"^\s*(if|foreach|for|while|switch|try|do)\b\s*[({]")
STRING_LITERAL = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'")
MAXIMUM_LINE_LENGTH = 120
MAXIMUM_RETURNS = 3
COMMENT_OR_STRING = re.compile(r"//[^\n]*|#(?!\[)[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'", re.DOTALL)
FUNCTION_DECLARATION = re.compile(r"\bfunction\b")
RETURN_STATEMENT = re.compile(r"\breturn\b")
NAMED_FUNCTION = re.compile(r"\bfunction\s+(\w+)\s*\(")
PEST_TEST_CASE = re.compile(r"^(it|test|describe)\(")
PEST_SCAFFOLD = re.compile(r"^(function\s+\w+|dataset\()")
STRICT_TYPES = re.compile(r"declare\s*\(\s*strict_types\s*=\s*1\s*\)")
FORCE_FILL = re.compile(r"->forceFill\(")
ARRAY_MERGE_INTO_ITSELF = re.compile(r"(\$[\w>-]+)\s*=\s*array_merge\(\s*(\$[\w>-]+)\s*,")
MEMO_ASSIGNMENT = re.compile(r"\?\?=")
MOCKERY_ON = re.compile(r"\bMockery::on\(")
SET_TEST_NOW = re.compile(r"\bsetTestNow\(")
HARDCODED_REQUEST_PATH = re.compile(r"\b(get|post|put|patch|delete|options)(Json)?\(\s*['\"]/[^'\"]")
THROWABLE_PARAMETER = re.compile(r"(^|[(,|])\s*\??\\?([\w\\]*\\)?(Throwable|\w*Exception|Error|TypeError|ValueError|ArgumentCountError)\s+\$")
FRAMEWORK_THROWABLE_HOOKS = {
    "failed",
    "report",
    "render",
    "shouldReport",
    "shouldntReport",
    "renderForConsole",
    "prepareException",
    "convertExceptionToResponse",
    "unauthenticated",
    "invalid",
    "invalidJson",
    "context",
}
INJECTED_ACTION = re.compile(r"\b\w+Action\s+\$")
MAXIMUM_INJECTED_ACTIONS = 2
LOG_CALL = re.compile(r"\bLog::")
TRAILING_COMMENT = re.compile(r"//.*|#(?!\[).*")
TERNARY = re.compile(r"\?:|(?:^|\s)\?\s")
CONCATENATION = re.compile(r"\"\"\s*\.\s*\$|\$\w+(?:\??->\w+|\[[^\]]*\])*\s*\.\s*\"\"")
GENERIC_ASSIGNMENT = re.compile(r"^\s*\$(data|result|item|value|handler|manager)\s*=(?![=>])")
FINAL_MODEL = re.compile(r"\bfinal\b.*\bclass\s+\w+\s+extends\s+\\?(?:[\w\\]*\\)?(Model|Authenticatable|Pivot|MorphPivot)\b")
STRICT_SEARCH_CALL = re.compile(r"\b(in_array|array_search)\(")
JSON_CALL = re.compile(r"\b(json_decode|json_encode)\(")
BOOLEAN_DECLARATION = re.compile(r"\bbool\s+\$(\w+)")
BOOLEAN_NAME = re.compile(r"(is|has|can|should|was|will)([A-Z0-9_]|$)")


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


def top_level_commas(text: str) -> int:
    depth = 0
    commas = 0

    for character in STRING_LITERAL.sub('""', text):
        depth += (character in "([{") - (character in ")]}")
        commas += character == "," and depth == 0

    return commas


def has_argument_after_open_paren(text: str) -> bool:
    plain_text = STRING_LITERAL.sub('""', text)
    open_positions: list[int] = []

    for position, character in enumerate(plain_text):
        if character == "(":
            open_positions.append(position)

        if character == ")" and open_positions:
            open_positions.pop()

    return bool(open_positions) and plain_text[open_positions[-1] + 1 :].strip() not in ("", ",")


def open_parens_before(text: str, end: int) -> list[int]:
    open_positions: list[int] = []

    for position, character in enumerate(text[:end]):
        if character == "(":
            open_positions.append(position)

        if character == ")" and open_positions:
            open_positions.pop()

    return open_positions


def is_call_paren(text: str, position: int) -> bool:
    token = TOKEN_BEFORE_PAREN.search(text[:position])

    if not token:
        return False

    word = token.group(1)

    return word in (")", "]") or (word.lower() not in NON_CALL_KEYWORDS and not word[0].isdigit())


def is_nested_new(text: str, position: int) -> bool:
    open_positions = open_parens_before(text, position)
    calls = [index for index in open_positions if is_call_paren(text, index)]

    if not calls:
        return False

    is_direct_argument = calls[-1] == open_positions[-1]

    return not (is_direct_argument and SOLE_SIMPLE_NEW.match(text[calls[-1] :]))


def nested_new_finding(line: str) -> str:
    if NEW_AFTER_COMMA.search(line):
        return "new inside a multi-argument list (hoist it)"

    plain_line = STRING_LITERAL.sub('""', line)
    nested = [match for match in NEW_KEYWORD.finditer(plain_line) if is_nested_new(plain_line, match.start())]

    return "new inside an argument list (hoist it unless it is the sole, simple argument)" if nested else ""


def broken_call_finding(stripped: str) -> str:
    if not stripped.endswith(","):
        return ""

    if has_argument_after_open_paren(stripped):
        return "call broken after its first argument (one argument per line)"

    is_plain_arguments = "=>" not in stripped and not stripped.startswith(("//", "*", "#"))

    return "several arguments on one line of a broken call" if is_plain_arguments and top_level_commas(stripped[:-1]) > 0 else ""


def is_comment_prose(line: str, in_docblock: bool) -> bool:
    if in_docblock:
        return not DOCBLOCK_LINE.match(line)

    return bool(LINE_COMMENT.search(line))


def docblock_line_numbers(lines: list[str]) -> tuple[set[int], set[int]]:
    numbers = set()
    annotation_numbers = set()
    opened_at = 0
    in_annotation = False

    for number, line in enumerate(lines, start=1):
        if not opened_at and line.strip().startswith("/**"):
            opened_at = number
            in_annotation = False

        if opened_at:
            numbers.add(number)
            in_annotation = bool(DOCBLOCK_ANNOTATION.match(line)) or (in_annotation and not DOCBLOCK_BLANK.match(line))

        if in_annotation:
            annotation_numbers.add(number)

        if opened_at and "*/" in line:
            opened_at = 0

    return numbers - annotation_numbers, annotation_numbers


def string_body_line_numbers(source: str) -> set[int]:
    numbers = set()

    def mark(start: int, end: int) -> None:
        first = source.count("\n", 0, start) + 1
        last = source.count("\n", 0, end) + 1
        numbers.update(range(first + 1, last + 1))

    def blank_heredoc(match: re.Match[str]) -> str:
        mark(match.start(), match.end())

        return re.sub(r"[^\n]", " ", match.group(0))

    without_heredocs = HEREDOC.sub(blank_heredoc, source)

    for match in COMMENT_OR_STRING.finditer(without_heredocs):
        if match.group(0)[0] in "'\"":
            mark(match.start(), match.end())

    return numbers


def is_test_file(path: str) -> bool:
    return path.endswith("Test.php")


def array_merge_into_itself(code: str) -> bool:
    match = ARRAY_MERGE_INTO_ITSELF.search(code)

    return bool(match) and match.group(1) == match.group(2)


def call_findings(line: str, code: str, path: str) -> list[str]:
    findings = [
        "forceFill (use update([...]))" if FORCE_FILL.search(code) else "",
        "array_merge into itself (collect the pieces, merge once after the loop)" if array_merge_into_itself(code) else "",
    ]

    if is_test_file(path):
        findings += [
            "Mockery::on (use withArgs() or Mockery::capture())" if MOCKERY_ON.search(code) else "",
            "setTestNow (use freezeTime() and travel())" if SET_TEST_NOW.search(code) else "",
            "hardcoded path in a request (use route())" if HARDCODED_REQUEST_PATH.search(line) else "",
        ]

    return findings


def line_findings(line: str, previous_line: str, in_docblock: bool, in_string: bool, path: str = "") -> list[str]:
    stripped = line.strip()

    if in_string:
        return []

    code = STRING_LITERAL.sub('""', line)
    findings = [
        "comment or docblock prose" if is_comment_prose(line, in_docblock) else "",
        "chain with more than one link on a line" if CHAINED_LINKS.search(code) or PROPERTY_THEN_CALL.search(code) else "",
        nested_new_finding(line),
        f"line over {MAXIMUM_LINE_LENGTH}" if len(code) > MAXIMUM_LINE_LENGTH else "",
        "control block without a blank line above it" if CONTROL_BLOCK.match(line) and previous_line and not previous_line.endswith(("{", ":", "<?php")) else "",
        broken_call_finding(stripped),
        *call_findings(line, code, path),
    ]

    return [finding + ": " + stripped[:100] for finding in findings if finding]


def single_line_calls(pattern: re.Pattern[str], code: str) -> list[tuple[str, str]]:
    calls = []

    for call in pattern.finditer(code):
        closing = matching_parenthesis(code, call.end() - 1)

        if closing != -1:
            calls.append((call.group(1), code[call.end() : closing]))

    return calls


def is_strict_search(arguments: str) -> bool:
    last_argument = arguments.rsplit(",", 1)[-1].strip()

    return "strict:" in arguments or (top_level_commas(arguments) == 2 and last_argument == "true")


def call_flag_findings(code: str) -> list[str]:
    loose_searches = [f"{name} without strict: true" for name, arguments in single_line_calls(STRICT_SEARCH_CALL, code) if not is_strict_search(arguments)]
    unchecked_json = [f"{name} without JSON_THROW_ON_ERROR" for name, arguments in single_line_calls(JSON_CALL, code) if "JSON_THROW_ON_ERROR" not in arguments]

    return loose_searches + unchecked_json


def boolean_name_findings(code: str) -> list[str]:
    return [
        f"boolean name without is/has/can/should/was/will (${name}, name the yes-or-no question)"
        for name in BOOLEAN_DECLARATION.findall(code)
        if not BOOLEAN_NAME.match(name)
    ]


def expression_findings(line: str, path: str) -> list[str]:
    if path.endswith(".blade.php") or LINE_COMMENT.search(line):
        return []

    code = TRAILING_COMMENT.sub("", STRING_LITERAL.sub('""', line))
    findings = [
        "ternary (use ??, match or a guard)" if TERNARY.search(code) else "",
        "concatenation (interpolate)" if CONCATENATION.search(code) else "",
        "generic name (name what it holds)" if GENERIC_ASSIGNMENT.match(code) else "",
        "final on an Eloquent model (models stay extendable)" if FINAL_MODEL.search(code) else "",
        *call_flag_findings(code),
        *boolean_name_findings(code),
    ]

    return [finding + ": " + line.strip()[:100] for finding in findings if finding]


def code_only(source: str) -> str:
    def blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return COMMENT_OR_STRING.sub(blank, source)


def function_bodies(code: str) -> list[tuple[int, int, int]]:
    bodies = []

    for declaration in FUNCTION_DECLARATION.finditer(code):
        opening = code.find("{", declaration.end())
        semicolon = code.find(";", declaration.end())
        is_bodiless = semicolon != -1 and (opening == -1 or semicolon < opening)
        closing = -1 if is_bodiless or opening == -1 else matching_brace(code, opening)

        if closing != -1:
            bodies.append((declaration.start(), opening, closing))

    return bodies


def matching_brace(code: str, opening: int) -> int:
    depth = 0

    for position in range(opening, len(code)):
        depth += (code[position] == "{") - (code[position] == "}")

        if depth == 0:
            return position

    return -1


def innermost_body(bodies: list[tuple[int, int, int]], position: int) -> tuple[int, int, int]:
    containing = [body for body in bodies if body[1] < position < body[2]]

    return max(containing, key=lambda body: body[1]) if containing else (-1, -1, -1)


def return_count_findings(path: str, source: str, numbers: set[int]) -> list[str]:
    code = code_only(source)
    bodies = function_bodies(code)
    return_counts: dict[tuple[int, int, int], int] = defaultdict(int)

    for statement in RETURN_STATEMENT.finditer(code):
        return_counts[innermost_body(bodies, statement.start())] += 1

    line_starts = [0] + [match.end() for match in re.finditer("\n", source)]
    added_offsets = [line_starts[number - 1] for number in numbers if number <= len(line_starts)]
    findings = []

    for body, count in return_counts.items():
        touched = any(body[0] <= offset <= body[2] for offset in added_offsets)

        if body[0] != -1 and touched and count > MAXIMUM_RETURNS:
            line_number = source.count("\n", 0, body[0]) + 1
            findings.append(f"{path}:{line_number} function with {count} returns, more than {MAXIMUM_RETURNS}")

    return findings


def line_number_at(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def pest_scaffold_findings(path: str, lines: list[str], numbers: set[int]) -> list[str]:
    if not is_test_file(path):
        return []

    last_case = max((number for number, line in enumerate(lines, start=1) if PEST_TEST_CASE.match(line)), default=0)

    return [
        f"{path}:{number} helper or dataset above a test (move it below the last test): {lines[number - 1].strip()[:100]}"
        for number in sorted(numbers)
        if number < last_case and number <= len(lines) and PEST_SCAFFOLD.match(lines[number - 1])
    ]


def is_tracked(path: str) -> bool:
    directory, name = os.path.split(os.path.abspath(path))

    try:
        listing = subprocess.run(["git", "-C", directory, "ls-files", "--error-unmatch", "--", name], capture_output=True, check=False)
    except OSError:
        return True

    return listing.returncode == 0


def strict_types_findings(path: str, source: str, lines: list[str], numbers: set[int]) -> list[str]:
    is_whole_file_added = bool(lines) and all(number in numbers for number, line in enumerate(lines, start=1) if line.strip())
    is_new_file = is_whole_file_added and not is_tracked(path)
    needs_declaration = source.startswith("<?php") and not path.endswith(".blade.php") and not STRICT_TYPES.search(source)

    return [f"{path}:1 new file without declare(strict_types=1)"] if is_new_file and needs_declaration else []


def signature_spans(code: str, name_pattern: str = r"\w+") -> list[tuple[str, int, int]]:
    spans = []

    for declaration in NAMED_FUNCTION.finditer(code):
        if not re.fullmatch(name_pattern, declaration.group(1)):
            continue

        opening = declaration.end() - 1
        closing = matching_parenthesis(code, opening)

        if closing != -1:
            spans.append((declaration.group(1), opening, closing))

    return spans


def matching_parenthesis(code: str, opening: int) -> int:
    depth = 0

    for position in range(opening, len(code)):
        depth += (code[position] == "(") - (code[position] == ")")

        if depth == 0:
            return position

    return -1


def throwable_parameter_findings(path: str, source: str, code: str, numbers: set[int]) -> list[str]:
    findings = []

    for name, opening, closing in signature_spans(code):
        if name in FRAMEWORK_THROWABLE_HOOKS:
            continue

        first_line = line_number_at(source, opening)

        for index, signature_part in enumerate(code[opening : closing + 1].split("\n")):
            number = first_line + index

            if number in numbers and THROWABLE_PARAMETER.search(signature_part):
                findings.append(f"{path}:{number} throwable parameter (pass the message or what the callee needs)")

    return findings


def action_findings(path: str, source: str, code: str, numbers: set[int]) -> list[str]:
    if not path.endswith("Action.php"):
        return []

    findings = []

    for _, start, end in signature_spans(code, "__construct"):
        first, last = line_number_at(source, start), line_number_at(source, end)
        injected = len(INJECTED_ACTION.findall(code[start:end]))

        if injected > MAXIMUM_INJECTED_ACTIONS and numbers.intersection(range(first, last + 1)):
            findings.append(f"{path}:{first} {injected} Actions injected (more than {MAXIMUM_INJECTED_ACTIONS}, move the orchestration to the caller)")

    for declaration, opening, closing in function_bodies(code):
        if not NAMED_FUNCTION.match(code, declaration) or NAMED_FUNCTION.match(code, declaration).group(1) != "execute":
            continue

        for call in LOG_CALL.finditer(code, opening, closing):
            number = line_number_at(source, call.start())

            if number in numbers:
                findings.append(f"{path}:{number} Log call in execute (give it its own named method)")

    return findings


def memoised_pipeline_findings(path: str, code: str, numbers: set[int]) -> list[str]:
    code_lines = code.splitlines()

    return [
        f"{path}:{number} memoised pipeline (resolve it in a named method, keep ??= on one line)"
        for number in sorted(numbers)
        if number < len(code_lines) and MEMO_ASSIGNMENT.search(code_lines[number - 1]) and code_lines[number].lstrip().startswith("->")
    ]


def base_test_case_findings(path: str, numbers: set[int]) -> list[str]:
    if not path.endswith("tests/TestCase.php") or not numbers:
        return []

    return [f"{path}:{min(numbers)} addition to the base TestCase (fake locally in the tests that need it)"]


def structure_findings(path: str, source: str, lines: list[str], numbers: set[int]) -> list[str]:
    code = code_only(source)

    return [
        *base_test_case_findings(path, numbers),
        *pest_scaffold_findings(path, lines, numbers),
        *memoised_pipeline_findings(path, code, numbers),
        *strict_types_findings(path, source, lines, numbers),
        *action_findings(path, source, code, numbers),
        *throwable_parameter_findings(path, source, code, numbers),
    ]


def file_findings(path: str, numbers: set[int]) -> list[str]:
    try:
        with open(path, errors="replace") as source_file:
            source = source_file.read()
    except OSError:
        return []

    lines = source.splitlines()
    findings = structure_findings(path, source, lines, numbers) + return_count_findings(path, source, numbers)
    existing_numbers = sorted(number for number in numbers if number <= len(lines))
    docblock_lines, annotation_lines = docblock_line_numbers(lines)
    string_lines = string_body_line_numbers(source)
    prose_lines = docblock_lines | annotation_lines | string_lines

    for number in existing_numbers:
        previous_line = lines[number - 2].strip() if number > 1 else ""
        new_findings = line_findings(lines[number - 1], previous_line, number in docblock_lines, number in string_lines, path)

        if number not in prose_lines:
            new_findings += expression_findings(lines[number - 1], path)

        findings.extend(f"{path}:{number} {finding}" for finding in new_findings)

    return findings


def main() -> int:
    numbers = added_line_numbers()
    findings = [finding for path in sys.argv[1:] for finding in file_findings(path, numbers.get(path, set()))]

    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:15]))

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
