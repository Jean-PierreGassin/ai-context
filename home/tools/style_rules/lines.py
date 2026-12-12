import fnmatch
import re
from collections.abc import Iterator

from changes import repository, setting
from style_rules.lexer import STRING, blanked
from style_rules.source import SCRIPT_FILES, Hit, SourceFile

MAXIMUM_LINE_LENGTH = 120

ANNOTATION = re.compile(
    r"@(?:param|var|return|phpstan|psalm|template|extends|implements|use|mixin|property|method|throws)\b"
)

SCREAMING_CONSTANT = re.compile(r"\s*(?:export\s+)?const\s+[A-Z][A-Z0-9_]+\s*[=:]")
TYPE_ALIAS = re.compile(r"\s*(?:export\s+)?type\s+\w")


def prose_lines(first: int, docblock: str) -> Iterator[int]:
    is_annotation = False

    for number, line in enumerate(docblock.split("\n"), first):
        prose = line.strip().strip("/*").strip()
        is_annotation = bool(prose) and (is_annotation or bool(ANNOTATION.match(prose)))

        if prose and not is_annotation:
            yield number


def comments(file: SourceFile) -> Iterator[Hit]:
    for first, comment in file.lexed.comments:
        is_docblock = file.path.endswith(".php") and comment.startswith("/**")
        is_directive = re.match(
            r"(?:<!--|//|/\*+|#|--)\s*(?:eslint|@ts-|prettier-ignore|istanbul|@vite-ignore|shellcheck|yaml-language-server"
            r"|noqa|type:|pragma|fmt:|go:|\+build|Output:|nolint|NOLINT|clang-format|swift-tools-version|swiftlint|ktlint"
            r"|rubocop|frozen_string_literal|stylelint|@phpstan|@psalm|phpcs|@codeCoverageIgnore|@formatter|/ <reference"
            r"|Unordered output:)",
            comment,
        )
        numbers = prose_lines(first, comment) if is_docblock else [first]

        if not is_directive:
            yield from ((number, "comment or docblock prose") for number in numbers if number in file.added)


def base_test_case(file: SourceFile) -> Iterator[Hit]:
    if file.path.endswith("tests/TestCase.php") and file.added:
        yield min(file.added), "addition to the base TestCase (fake locally in the tests that need it)"


def long_lines(file: SourceFile) -> Iterator[Hit]:
    if not file.path.endswith(".php"):
        return

    codes = file.lexed.code.split("\n")
    commented = {first + offset for first, text in file.lexed.comments for offset in range(text.count("\n") + 1)}

    for number, line in file.added_in(file.source):
        is_string_body = not codes[number - 1].strip() and number not in commented
        is_too_long = len(re.sub(STRING, '""', line)) > MAXIMUM_LINE_LENGTH

        if is_too_long and not is_string_body and not re.match(r"\s*\*\s*@(?:method|property|mixin)\b", line):
            yield number, "line over 120"


def ternaries_in(expression: str) -> int:
    plain = re.sub(r"\?\?=?|\?\.|\?(?=:)|(?<=[\w\])])\?(?=\()", "", expression)

    return min(plain.count("?"), plain.count(":"))


def several_ternaries(file: SourceFile) -> Iterator[Hit]:
    for number, code in file.added_in(file.lexed.code) if file.path.endswith(SCRIPT_FILES) else ():
        bound = re.findall(r"\s(?::|@|v-[\w-]+:?)[\w.:-]*=\"([^\"]*)\"", file.lines[number - 1])
        bound_values = bound if file.path.endswith(".vue") else []
        expressions = [code, *(re.sub(STRING, lambda quoted: blanked(quoted[0]), value) for value in bound_values)]

        if not TYPE_ALIAS.match(code) and any(ternaries_in(expression) > 1 for expression in expressions):
            yield number, "more than one ternary on a line (use a guard, a lookup or a named variable)"


def screaming_constants(file: SourceFile) -> Iterator[Hit]:
    globs = [line.split()[1].lower() for line in setting("style-check") if re.match(r"camel-case-constants\s+\S", line)]
    names = (repository(file.repo), repository(file.repo).split("/")[-1]) if globs else ()

    if not file.path.endswith(SCRIPT_FILES) or not any(fnmatch.filter(names, glob) for glob in globs):
        return

    for number, code in file.added_in(file.lexed.code):
        if SCREAMING_CONSTANT.match(code):
            yield number, "SCREAMING_SNAKE_CASE constant (use camelCase)"
