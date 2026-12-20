import re
from collections.abc import Iterator

from changes import is_test, try_git
from style_rules.lexer import collapsed
from style_rules.source import BRACE_FILES, SCRIPT_FILES, Hit, SourceFile

CONFIG_PATH = re.compile(r"(^|/)(config|migrations|database|fixtures|seeders|factories)/|\.config\.\w+$")
LIST_NAME = re.compile(r"(?:new\s+)?[\w$.:>-]+\(|[\w$'\" ]+(?:=>|[:=])\s*(?=[\[({])")

INLINE = "put its value inline where it is used"


def is_mostly_numbers(code: str) -> bool:
    items = re.findall(r"[^\s,()\[\]{};][^,()\[\]{};]*", LIST_NAME.sub("(", code))
    numbers = sum(bool(re.match(r"[+-]?(?:0x[\da-fA-F]+|[\d._]+)\s*$", item)) for item in items)
    is_data_row = numbers == len(items) and not LIST_NAME.search(code)

    return is_data_row or numbers - (len(items) - numbers) > 1


def is_named(code: str, start: int) -> bool:
    name_reach = 200
    before = code[max(0, start - name_reach) : start]

    return bool(
        re.search(r"(?:(?<![=!<>])=|:=|=>|\bcase|[\w$\"'`]\s*:)\s*-?\s*$", before)
        or re.search(
            r"(?:[\w$\])\"']\s*(?::[^=:]*[^=:<>!])?=(?![=>])|[\"']\s*=>|[\w$\"'`]\s*:)(?:[\s\w$.*/+%-]|->)*$", before
        )
    )


def numbers_to_name(file: SourceFile, code: str) -> list[re.Match[str]]:
    if is_test(file.path) or CONFIG_PATH.search(file.path) or not file.path.endswith((*BRACE_FILES, ".py")):
        return []

    numbers = re.finditer(r"(?<![\w.$#@])\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.])(?!\s*=>)", code)

    return [number for number in numbers if number[0] not in {"0", "1", "2", "0.0", "1.0", "0.5", "255", "100"}]


def unnamed_literals(file: SourceFile) -> Iterator[Hit]:
    for number, code in file.added_in(file.logic):
        sized = r"(?:paginate|simplePaginate|cursorPaginate|limit|take|skip|chunk|chunkById|round)\(\s*-?$"
        unnamed = [
            found[0]
            for found in numbers_to_name(file, code)
            if not is_named(code, found.start()) and not re.search(sized, code[: found.start()])
        ]
        is_constant = re.match(
            r"\s*(?:(?:export|public|private|protected|final|static|pub|readonly)\s+)*"
            r"(?:const|define\(|static\s+final|enum)\b|[A-Z][A-Z0-9_]*\s*(?::[^=]+)?=",
            code,
        )

        if unnamed and not is_constant and not is_mostly_numbers(code):
            yield number, f"unnamed literal {unnamed[0]} (name it with a local variable)"


def is_in_function(file: SourceFile, offset: int) -> bool:
    if any(block.kind == "function" and block.opening <= offset < block.closing for block in file.blocks):
        return True

    code = file.lexed.code
    statement = code[max(code.rfind(character, 0, offset) for character in ";{}") + 1 : offset]
    arrows = re.finditer(r"\bfn\s*\([^()]*\)[^=]*=>" if file.path.endswith(".php") else r"=>", statement)
    bodies = [collapsed(statement[arrow.end() :]) for arrow in arrows]

    return any(re.match(r"[^,()\[\]{}]*(?:[(\[{][^)\]}]*)?$", body) for body in bodies)


def is_known_elsewhere(file: SourceFile, name: str) -> bool:
    search = ("grep", "--full-name", "-l", "-w", "-e", name)
    users = try_git(file.repo, *search, "--untracked", "--", ":/").splitlines()

    return any(user != file.path for user in users) or bool(try_git(file.repo, *search, file.base, "--", ":/"))


def is_filled_later(file: SourceFile, name: str, code: str) -> bool:
    starts_empty = re.search(
        r"=\s*(?:\[\s*\]|\{\s*\}"
        r"|(?:set|dict|list|deque|defaultdict|OrderedDict|Counter|new\s+(?:Map|Set|WeakMap|Array))\([^)]*\))\s*;?\s*$",
        code,
    )
    changes = (
        rf"(?<![\w$.]){name}\s*(?:\[[^\]\n]*\]\s*=(?!=)"
        r"|\.(?:append|add|update|setdefault|pop|clear|extend|insert|remove|discard|push|set|delete)\()"
        rf"|\b(?:global|del)\s+[\w\s,]*\b{name}\b"
    )

    return bool(starts_empty or re.search(changes, file.lexed.code))


def uses_of(file: SourceFile, name: str) -> list[int]:
    return [use.start() for use in re.finditer(rf"(?<![\w$])(?<!(?<!\.\.)\.){name}(?![\w$])", file.lexed.text)]


def single_use_constants(file: SourceFile) -> Iterator[Hit]:
    definitions = {
        ".php": r"\s*(?:(?:public|private|protected|final)\s+)*const\s+(?:\??[\w\\|]+\s+)?([A-Z][A-Z0-9_]+)\s*=",
        ".py": r"([A-Z][A-Z0-9_]+)\s*(?::[^=]+)?=(?!=)",
        SCRIPT_FILES: r"(?:export\s+)?const\s+([A-Z][A-Z0-9_]+)\b",
    }
    definition = next((pattern for suffix, pattern in definitions.items() if file.path.endswith(suffix)), None)

    if not definition or CONFIG_PATH.search(file.path) or file.path.endswith(".vue"):
        return

    for number, code in file.added_in(file.lexed.code):
        defined = re.match(definition, code)

        if not defined or is_filled_later(file, defined[1], code):
            continue

        uses = [offset for offset in uses_of(file, defined[1]) if file.line_at(offset) != number]

        if len(uses) == 1 and is_in_function(file, uses[0]) and not is_known_elsewhere(file, defined[1]):
            assigned = re.split(r";|\n(?=[^\s)\]}])", file.logic[file.logic.index(code) :], maxsplit=1)[0]
            advice = (
                "make it a local variable there, its number needs a name"
                if numbers_to_name(file, assigned)
                else "put its value inline, or in a local variable, where it is used"
            )
            yield number, f"constant {defined[1]} is used once ({advice})"
