import fnmatch
import re
from collections.abc import Iterator

import policy
from changes import repository, setting
from style_rules.docs import is_published_doc
from style_rules.fragments import ADJECTIVES
from style_rules.lexer import STRING, blanked
from style_rules.source import CODE_FILES, SCRIPT_FILES, Hit, SourceFile


def prose_lines(first: int, docblock: str) -> Iterator[int]:
    annotation = r"@(?:param|var|return|phpstan|psalm|template|extends|implements|use|mixin|property|method|throws)\b"
    is_annotation = False

    for number, line in enumerate(docblock.split("\n"), first):
        prose = line.strip().strip("/*").strip()
        is_annotation = bool(prose) and (is_annotation or bool(re.match(annotation, prose)))

        if prose and not is_annotation:
            yield number


def comments(file: SourceFile) -> Iterator[Hit]:
    for first, comment in file.lexed.comments:
        is_docblock = file.path.endswith(".php") and comment.startswith("/**")
        is_directive = re.match(
            r"(?:<!--|//|/\*+|#|--)\s*(?:eslint|@ts-|prettier-ignore|istanbul|@vite-ignore|shellcheck|yaml-language-server"
            r"|noqa|type:|pragma|fmt:|go:|\+build|Output:|nolint|NOLINT|clang-format|swift-tools-version|swiftlint|ktlint"
            r"|rubocop|frozen_string_literal|stylelint|@phpstan|@psalm|phpcs|@codeCoverageIgnore|@formatter|/ <reference|@amp-agent-mode"
            r"|Unordered output:|tflint-ignore|checkov:|tfsec:|trivy:)",
            comment,
        )
        numbers = prose_lines(first, comment) if is_docblock else [first]

        added = [number for number in numbers if number in file.added]

        if added and not is_directive and not is_published_doc(file, first, comment):
            yield from (
                (number, "comment or docblock prose (make the code say it, then delete the comment)")
                for number in added
            )


def base_test_case(file: SourceFile) -> Iterator[Hit]:
    if file.path.endswith("tests/TestCase.php") and file.added:
        yield min(file.added), "addition to the base TestCase (fake locally in the tests that need it)"


def long_lines(file: SourceFile) -> Iterator[Hit]:
    if not file.path.endswith(CODE_FILES) or policy.project_formats(file.repo, file.path):
        return

    maximum_length = 120
    codes = file.lexed.code.split("\n")
    logic = file.logic.split("\n")
    commented = {first + offset for first, text in file.lexed.comments for offset in range(text.count("\n") + 1)}

    for number, line in file.added_in(file.source):
        is_string_body = not codes[number - 1].strip() and number not in commented
        is_markup = file.path.endswith(".vue") and not logic[number - 1].strip()
        is_too_long = len(line if is_markup else re.sub(STRING, '""', line)) > maximum_length

        if is_too_long and not is_string_body and not re.match(r"\s*\*\s*@(?:method|property|mixin)\b", line):
            yield number, "line over 120 characters (break it up)"


def ternaries_in(expression: str) -> int:
    plain = re.sub(r"\?\?=?|\?\.|\?(?=:)|(?<=[\w\])])\?(?=\()", "", expression)

    return min(plain.count("?"), plain.count(":"))


def several_ternaries(file: SourceFile) -> Iterator[Hit]:
    for number, code in file.added_in(file.lexed.code) if file.path.endswith(SCRIPT_FILES) else ():
        bound = re.findall(r"\s(?::|@|v-[\w-]+:?)[\w.:-]*=\"([^\"]*)\"", file.lines[number - 1])
        bound_values = bound if file.path.endswith(".vue") else []
        expressions = [code, *(re.sub(STRING, lambda quoted: blanked(quoted[0]), value) for value in bound_values)]

        if not re.match(r"\s*(?:export\s+)?type\s+\w", code) and any(
            ternaries_in(expression) > 1 for expression in expressions
        ):
            yield number, "more than one ternary on a line (use a guard, a lookup or a named variable)"


def screaming_constants(file: SourceFile) -> Iterator[Hit]:
    globs = [line.split()[1].lower() for line in setting("style-check") if re.match(r"camel-case-constants\s+\S", line)]
    name = repository(file.repo) if globs else ""

    if not file.path.endswith(SCRIPT_FILES) or not any(
        fnmatch.filter((name, name.split("/")[-1]), glob) for glob in globs
    ):
        return

    for number, code in file.added_in(file.lexed.code):
        if re.match(r"\s*(?:export\s+)?const\s+[A-Z][A-Z0-9_]+\s*[=:]", code):
            yield number, "SCREAMING_SNAKE_CASE constant (use camelCase)"


def is_outside_contract(file: SourceFile, offset: int) -> bool:
    outer = [block for block in file.blocks if block.opening < offset < block.closing]
    attributes = [re.split(r"[;}]", file.lexed.code[: block.start])[-1] for block in outer]
    derives = r"#\[(?:cfg_attr\([^\]]*)?derive\([^\]]*\b(?:Parser|Args|Subcommand|Serialize|Deserialize)\b"

    return file.path.endswith(".rs") and any(re.search(derives, text) for text in attributes)


def boolean_names(file: SourceFile) -> Iterator[Hit]:
    if not file.path.endswith((".rs", ".py", ".swift", *SCRIPT_FILES)):
        return

    for found in re.finditer(
        r"(?<![\w$.\[])(\w+)\??\s*:\s*(?:Option<bool>|Optional\[bool\]|(?:None\s*\|\s*)?bool\b(?:\s*\|\s*None\b)?"
        r"|boolean\b(?:\s*\|\s*(?:null|undefined)\b)*|Bool\b\??)(?=\s*(?:[,;)={}]|$))",
        file.logic,
        re.MULTILINE,
    ):
        number = file.line_at(found.start())
        is_question = re.match(
            rf"_?(?:(?:is|has|can|should|was|will)(?:[A-Z0-9_]|$)|(?:IS|HAS|CAN|SHOULD|WAS|WILL)(?:_|$)|{ADJECTIVES}$)",
            found[1],
        )

        if number in file.added and not is_question and not is_outside_contract(file, found.start()):
            yield (
                number,
                "boolean name without is/has/can/should/was/will (name the yes-or-no question, such as isActive or visible)",
            )
