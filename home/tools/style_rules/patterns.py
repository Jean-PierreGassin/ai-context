import re
from collections.abc import Iterator

from style_rules.fragments import ADJECTIVES, FLUENT, MODEL
from style_rules.lexer import collapsed
from style_rules.source import Hit, SourceFile


def nested_parentheses(depth: int) -> str:
    return rf"(?:[^()]|\({nested_parentheses(depth - 1)}\))*" if depth else "[^()]*"


def nested_brackets(depth: int) -> str:
    inner = f"{nested_brackets(depth - 1)}*" if depth else r"[^()\[\]]*"

    return rf"(?:[^()\[\]]|\({inner}\)|\[{inner}\])"


NESTED = nested_parentheses(depth=4)
ELEMENT = nested_brackets(depth=4)


def rows_for(file: SourceFile, table: str) -> Iterator[list[str]]:
    for row in (
        table.replace("NESTED", NESTED)
        .replace("ELEMENT", ELEMENT)
        .replace("MODEL", MODEL)
        .replace("FLUENT", FLUENT)
        .replace("ADJECTIVES", ADJECTIVES)
        .strip()
        .split("\n")
    ):
        scope, *columns = re.split(r"\s{2,}", row.strip())

        if re.search(scope.replace("PHP", r"(?<!\.blade)\.php"), file.path):
            yield columns


def line_patterns(file: SourceFile) -> Iterator[Hit]:
    texts = {"code": file.lexed.code, "text": file.lexed.text, "prose": file.prose}
    texts["short"] = "\n".join(collapsed(line.strip()) for line in file.lexed.code.split("\n"))

    for text, message, pattern in rows_for(
        file,
        r"""
        \.php$  code  chain of more than one call on a line (put each call on its own line)  ^(?!.*(?:FLUENT)).*?(?:\??->\w+\(NESTED\)\??->\w+\(|\b(?:[A-Z]\w*|self|static)::(?!query\(\)|factory\()\w+\(NESTED\)\??->\w+\()
        \.php$  code  chain of more than three fluent calls on a line (put each call on its own line)  ^(?=.*(?:FLUENT)).*?(?:(?:\??->|\b(?:[A-Z]\w*|self|static)::(?!query\(\)|factory\())\w+\(NESTED\)(?:\??->\w+\b(?!\())*){4}
        \.php$  code  chain of more than one call inside an argument (put each call on its own line, fluent builders included)  ^(?=.*(?:FLUENT)).*?(?:\w\((?:[^()]|\(NESTED\))*?|^\s*(?!.*;\s*$)(?:(?:static\s+)?fn\s*\([^)]*\)\s*=>\s*|[^=()]*=>\s*)?[$\w\\]*(?:::\w+\(NESTED\))?(?:\??->\w+)*?)(?:\??->\w+\(NESTED\)\??->\w+\(|\b(?:[A-Z]\w*|self|static)::(?!query\(\)|factory\()\w+\(NESTED\)\??->\w+\()
        PHP$  code  array with several key => value pairs on one line (one pair per line, with a trailing comma)  \[(?=ELEMENT*=>)ELEMENT*,\s*[^\s\]]|^\s*ELEMENT*=>ELEMENT*,\s*[^\s\])]
        \.php$  code  new inside an argument list (build it in a named variable first, unless it is the sole, simple argument)  ^(?!\s*(?:return\s+)?event\(\s*new\s+[\w\\]+\((?!.*\bnew\s)).*?(?:,\s*new\s|(?<![\w\\])(?!(?:and|array|case|catch|echo|else|elseif|fn|for|foreach|function|if|include|list|match|or|print|require|return|switch|throw|use|while|xor|yield)\b|\d)[\w\\]+\s*\((?!\s*\w+:\s*new\s+[\w\\]+(?:\(\s*(?:[\w$:>.-]|'[^']*'|"[^"]*")*\s*\))?\s*\))(?:[^()]|\(NESTED\)|\((?!NESTED\))|\((?=[^()]*\bnew\s))*?\b(?!(?<=\w\()new\s+[\w\\]+(?:\(\s*(?:[\w$:>.-]|'[^']*'|"[^"]*")*\s*\))?\s*\))new\s)
        \.php$  code  event(new ...) with several arguments on one line (one argument per line)  \bevent\(\s*new\s+[\w\\]+\((?:[^()]|\(NESTED\))*,(?:[^()]|\(NESTED\))*\S(?:[^()]|\(NESTED\))*\)
        \.php$  code  forceFill (it skips $fillable; use update([...]) with fillable attributes)  ->forceFill\(
        \.php$  code  array_merge into itself (collect the pieces, merge once after the loop)  (\$[\w>-]+)\s*=\s*array_merge\(\s*\1\s*,
        \.php$  short  call broken after its first argument (one argument per line)  \(\s*[^\s(,][^(]*,$
        \.php$  short  several arguments on one line of a broken call (one argument per line)  ^(?!.*=>)[^,()\[\]{}]*,.+,$
        PHP$  code  ternary on a null check (use ?? or ?->)  (?:isset\(|is_null\(|[!=]==?\s*null\b|\bnull\s*[!=]==?).*(?:^|\s)\?\s
        PHP$  code  ternary (use if, match or a guard)  ^(?!.*(?:isset\(|is_null\(|[!=]==?\s*null\b|\bnull\s*[!=]==?)).*?(?:^|\s)\?\s
        PHP$  code  fresh() can return null (it does when the row was deleted; check for null before reading from it)  ->fresh\(\)->
        PHP$  code  concatenation (interpolate the variables instead)  ["']\s*\.\s*\$|\$\w+(?:\??->\w+|\[[^\]]*\])*\s*\.\s*["']
        PHP$  code  final on an Eloquent model (drop final; models stay extendable)  \bfinal\b.*MODEL
        PHP$  code  in_array or array_search without strict: true (it compares loosely; pass strict: true where the types already match)  \b(?:in_array|array_search)\((?!NESTED(?:strict:|,\s*true\s*\)))NESTED\)
        PHP$  code  json_decode or json_encode without JSON_THROW_ON_ERROR (failures return null or false silently; add the flag and handle JsonException)  \bjson_(?:de|en)code\((?!NESTEDJSON_THROW_ON_ERROR)NESTED\)
        PHP$  code  boolean name without is/has/can/should/was/will (name the yes-or-no question, such as isActive or visible)  \bbool\s+\$(?!(?:is|has|can|should|was|will)(?:[A-Z0-9_]|\b)|ADJECTIVES\b)\w+
        Test\.php$  code  Mockery::on (use withArgs() or Mockery::capture())  \bMockery::on\(
        Test\.php$  code  setTestNow (use freezeTime() and travel())  \bsetTestNow\(
        Test\.php$  text  hardcoded path in a request (use route())  \b(?:get|post|put|patch|delete|options)(?:Json)?\(\s*['"]/[^'"]
        Test\.php$  code  skipped or focused test (fix it, or leave it failing and say what blocks it)  ->only\(\)|(?:->|^\s*)todo\(|->skip\((?:'[^']*'|"[^"]*"|true\b.*)?\)|(?:->|::)markTestIncomplete\(
        \.(?:test|spec)\.[cm]?[jt]sx?$  code  skipped or focused test (fix it, or leave it failing and say what blocks it)  (?<![\w.])(?:it|test|describe)(?:\.\w+)*\.(?:(?:skip|todo|only)\.each\b|(?:todo|only)\(|skip\(\s*['"`])|(?<![\w.])(?:it|describe)(?:\.\w+)*\.skip\(|(?<![\w.])(?:(?:x(?:it|test|describe)|fdescribe)(?:\.each\b|\()|fit(?:\.each\b|\(\s*['"`]))
        (?:^|/)test_\w+\.py$|_test\.py$  code  skipped or focused test (fix it, or leave it failing and say what blocks it)  \bpytest\.mark\.skip\b|@(?:unittest\.)?(?:skip|expectedFailure)\b
        \.(?:vue|[jt]sx?|[mc]js)$  code  if without braces (add braces)  ^\s*(?:\}\s*else\s+)?if\s*\(NESTED\)\s*[^\s{]
        \.mdx?$  prose  em dash (use a comma, a colon or two sentences)  —
        \.mdx?$  prose  emoji in a document (remove it)  [⌚⌛⏩-⏳◽◾☀-⛿✅✊✋✨❌❎❓-❗\u2795-➗➰➿⬛⬜⭐⭕️\U0001f004-\U0001faff]
        \.vue$  code  SFC <style> block (use utilities or design-system components)  ^\s*<style
        """,
    ):
        yield from ((number, message) for number, line in file.added_in(texts[text]) if re.search(pattern, line))
