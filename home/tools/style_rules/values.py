from __future__ import annotations

import re
from collections.abc import Iterator

from changes import try_git
from style_rules.lexer import collapsed
from style_rules.source import BRACE_FILES, SCRIPT_FILES, Hit, SourceFile

TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|specs?)/|\.(test|spec)\.\w+$|Test\.php$|_test\.\w+$|(^|/)test_[^/]*\.py$"
)
CONFIG_PATH = re.compile(r"(^|/)(config|migrations|database|fixtures|seeders|factories)/|\.config\.\w+$")

NUMBER = re.compile(r"(?<![\w.$#@])\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.])(?!\s*=>)")
PLAIN_NUMBERS = {"0", "1", "2", "0.0", "1.0", "0.5", "255", "100"}
ASSIGNED = r"(?<![=!<>])=|:=|=>|\bcase|[\w$\"'`]\s*:"
DECLARED = r"[\w$\])\"']\s*(?::[^=:]*[^=:<>!])?=(?![=>])|[\"']\s*=>|[\w$\"'`]\s*:"
NAMED_BEFORE = re.compile(rf"(?:(?:{ASSIGNED})\s*-?|(?:{DECLARED})(?:[\s\w$.*/+%-]|->)*)\s*$")
CONSTANT = re.compile(
    r"\s*(?:(?:export|public|private|protected|final|static|pub|readonly)\s+)*(?:const|define\(|static\s+final|enum)\b"
    r"|[A-Z][A-Z0-9_]*\s*(?::[^=]+)?="
)
LIST_NAME = re.compile(r"(?:new\s+)?[\w$.:>-]+\(|[\w$'\" ]+(?:=>|[:=])\s*(?=[\[({])")
LISTED_ITEM = re.compile(r"[^\s,()\[\]{};][^,()\[\]{};]*")
LISTED_NUMBER = re.compile(r"[+-]?(?:0x[\da-fA-F]+|[\d._]+)\s*$")

PHP_DEFINITION = r"\s*(?:(?:public|private|protected|final)\s+)*const\s+(?:\??[\w\\|]+\s+)?([A-Z][A-Z0-9_]+)\s*="
PYTHON_DEFINITION = r"([A-Z][A-Z0-9_]+)\s*(?::[^=]+)?=(?!=)"
SCRIPT_DEFINITION = r"(?:export\s+)?const\s+([A-Z][A-Z0-9_]+)\b"
NEW_CONTAINER = r"(?:set|dict|list|deque|defaultdict|OrderedDict|Counter|new\s+(?:Map|Set|WeakMap|Array))\([^)]*\)"
EMPTY_CONTAINER = re.compile(rf"=\s*(?:\[\s*\]|\{{\s*\}}|{NEW_CONTAINER})\s*;?\s*$")
CHANGING_CALL = r"\.(?:append|add|update|setdefault|pop|clear|extend|insert|remove|discard|push|set|delete)\("
CHANGE = rf"(?<![\w$.]){{0}}\s*(?:{CHANGING_CALL}|\[[^\]\n]*\]\s*=(?!=))|\b(?:global|del)\s+[\w\s,]*\b{{0}}\b"
USE = r"(?<![\w$])(?<!(?<!\.\.)\.){0}(?![\w$])"
REACHES_END = re.compile(r"[^,()\[\]{}]*(?:[(\[{][^)\]}]*)?$")


def is_mostly_numbers(code: str) -> bool:
    items = LISTED_ITEM.findall(LIST_NAME.sub("(", code))
    numbers = sum(bool(LISTED_NUMBER.match(item)) for item in items)
    is_data_row = numbers == len(items) and not LIST_NAME.search(code)

    return is_data_row or numbers - (len(items) - numbers) > 1


def is_named(code: str, start: int) -> bool:
    name_reach = 200

    return bool(NAMED_BEFORE.search(code[max(0, start - name_reach) : start]))


def unnamed_literals(file: SourceFile) -> Iterator[Hit]:
    if TEST_PATH.search(file.path) or CONFIG_PATH.search(file.path) or not file.path.endswith((*BRACE_FILES, ".py")):
        return

    for number, code in file.added_in(file.logic):
        literals = [literal for literal in NUMBER.finditer(code) if literal[0] not in PLAIN_NUMBERS]
        unnamed = [literal[0] for literal in literals if not is_named(code, literal.start())]

        if unnamed and not CONSTANT.match(code) and not is_mostly_numbers(code):
            yield number, f"unnamed literal {unnamed[0]} (name it with a local variable)"


def is_in_function(file: SourceFile, offset: int) -> bool:
    if any(block.kind == "function" and block.opening <= offset < block.closing for block in file.blocks):
        return True

    arrow = r"\bfn\s*\([^()]*\)[^=]*=>" if file.path.endswith(".php") else r"=>"
    code = file.lexed.code
    statement = code[max(code.rfind(character, 0, offset) for character in ";{}") + 1 : offset]
    arrow_bodies = [statement[found.end() :] for found in re.finditer(arrow, statement)]

    return any(REACHES_END.match(collapsed(body)) for body in arrow_bodies)


def is_known_elsewhere(file: SourceFile, name: str) -> bool:
    search = ("grep", "--full-name", "-l", "-w", "-e", name)
    users = try_git(file.repo, *search, "--untracked", "--", ":/").splitlines()

    return any(user != file.path for user in users) or bool(try_git(file.repo, *search, file.base, "--", ":/"))


def single_use_constants(file: SourceFile) -> Iterator[Hit]:
    checked = ((".php", PHP_DEFINITION), (".py", PYTHON_DEFINITION), (SCRIPT_FILES, SCRIPT_DEFINITION))
    definition = next((pattern for suffix, pattern in checked if file.path.endswith(suffix)), None)

    if not definition or CONFIG_PATH.search(file.path) or file.path.endswith(".vue"):
        return

    for number, code in file.added_in(file.lexed.code):
        defined = re.match(definition, code)

        if not defined or EMPTY_CONTAINER.search(code) or re.search(CHANGE.format(defined[1]), file.lexed.code):
            continue

        uses = [use.start() for use in re.finditer(USE.format(defined[1]), file.lexed.text)]
        uses = [offset for offset in uses if file.line_at(offset) != number]

        if len(uses) == 1 and is_in_function(file, uses[0]) and not is_known_elsewhere(file, defined[1]):
            yield number, f"constant {defined[1]} is used once (name it with a local variable where it is used)"
