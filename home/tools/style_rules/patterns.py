import re
from collections.abc import Iterator

from style_rules.fragments import ADJECTIVES, FLUENT, MODEL
from style_rules.lexer import collapsed
from style_rules.source import Hit, SourceFile


def nested_parentheses(depth: int) -> str:
    return rf"(?:[^()]|\({nested_parentheses(depth - 1)}\))*" if depth else "[^()]*"


NESTED = nested_parentheses(depth=4)


def rows_for(file: SourceFile, table: str) -> Iterator[list[str]]:
    for row in (
        table.replace("NESTED", NESTED)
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
        \.php$  code  chain with more than one link on a line  ^(?!.*(?:FLUENT)).*?(?:\??->\w+\(NESTED\)\??->|(?:\$(?!this\b)\w+|\$this\??->\w+|\))(?:\??->\w+){2,}\s*\(|\b(?:[A-Z]\w*|self|static)::(?!query\(\)|factory\()\w+\(NESTED\)\??->\w+)
        \.php$  code  new inside an argument list (hoist it unless it is the sole, simple argument)  ^(?!\s*(?:return\s+)?event\(\s*new\s+[\w\\]+\((?!.*\bnew\s)).*?(?:,\s*new\s|(?<![\w\\])(?!(?:and|array|case|catch|echo|else|elseif|fn|for|foreach|function|if|include|list|match|or|print|require|return|switch|throw|use|while|xor|yield)\b|\d)[\w\\]+\s*\((?:[^()]|\(NESTED\)|\((?!NESTED\))|\((?=[^()]*\bnew\s))*?\b(?!(?<=\w\()new\s+[\w\\]+(?:\(\s*(?:[\w$:>.-]|'[^']*'|"[^"]*")*\s*\))?\s*\))new\s)
        \.php$  code  event(new ...) with several arguments on one line (one argument per line)  \bevent\(\s*new\s+[\w\\]+\((?:[^()]|\(NESTED\))*,(?:[^()]|\(NESTED\))*\S(?:[^()]|\(NESTED\))*\)
        \.php$  code  forceFill (use update([...]))  ->forceFill\(
        \.php$  code  array_merge into itself (collect the pieces, merge once after the loop)  (\$[\w>-]+)\s*=\s*array_merge\(\s*\1\s*,
        \.php$  short  call broken after its first argument (one argument per line)  \(\s*[^\s(,][^(]*,$
        \.php$  short  several arguments on one line of a broken call  ^(?!.*=>)[^,()\[\]{}]*,.+,$
        PHP$  code  ternary ?: (use match or a guard)  \?:
        PHP$  code  ternary (use ??, match or a guard)  (?:^|\s)\?\s
        PHP$  code  concatenation (interpolate)  ["']\s*\.\s*\$|\$\w+(?:\??->\w+|\[[^\]]*\])*\s*\.\s*["']
        PHP$  code  final on an Eloquent model (models stay extendable)  \bfinal\b.*MODEL
        PHP$  code  in_array or array_search without strict: true  \b(?:in_array|array_search)\((?!NESTED(?:strict:|,\s*true\s*\)))NESTED\)
        PHP$  code  json_decode or json_encode without JSON_THROW_ON_ERROR  \bjson_(?:de|en)code\((?!NESTEDJSON_THROW_ON_ERROR)NESTED\)
        PHP$  code  boolean name without is/has/can/should/was/will (name the yes-or-no question)  \bbool\s+\$(?!(?:is|has|can|should|was|will)(?:[A-Z0-9_]|\b)|ADJECTIVES\b)\w+
        Test\.php$  code  Mockery::on (use withArgs() or Mockery::capture())  \bMockery::on\(
        Test\.php$  code  setTestNow (use freezeTime() and travel())  \bsetTestNow\(
        Test\.php$  text  hardcoded path in a request (use route())  \b(?:get|post|put|patch|delete|options)(?:Json)?\(\s*['"]/[^'"]
        \.(?:vue|[jt]sx?|[mc]js)$  code  if without braces  ^\s*(?:\}\s*else\s+)?if\s*\(NESTED\)\s*[^\s{]
        \.mdx?$  prose  em dash (use a comma, a colon or two sentences)  —
        \.mdx?$  prose  emoji in a document  [⌚⌛⏩-⏳◽◾☀-⛿✅✊✋✨❌❎❓-❗\u2795-➗➰➿⬛⬜⭐⭕️\U0001f004-\U0001faff]
        \.vue$  code  SFC <style> block (use utilities or design-system components)  ^\s*<style
        """,
    ):
        yield from ((number, message) for number, line in file.added_in(texts[text]) if re.search(pattern, line))


def spanning_patterns(file: SourceFile) -> Iterator[Hit]:
    for message, pattern in rows_for(
        file,
        r"""
        \.php$  control block without a blank line above it  (?<!<\?ph)[^\s{:][ \t]*\n(?P<at>[ \t]*(?:if|foreach|for|while|switch|try|do)\b\s*[({])
        \.rs$  control block without a blank line above it  [^\s{(\[,=>|&:][ \t]*\n(?P<at>[ \t]*(?:if|for|while|loop|match)\b(?![ \t]*(?:(?:[:+\-*/%&|^]|<<|>>|&\^)?=|,|\.))(?:[^\n]*\{[ \t]*$|(?![ \t]*(?::|\+\+|--|<)|[(\[]|(?<=for)[ \t]+(?:[A-Z]|dyn\b|[a-z_]\w*::|(?:[&*(\[]|fn\b)(?![^\n]*\bin\b)|\w+[ \t]*$))(?:(?!=>)[^\n;{}])*\n(?:(?:(?!=>)[^\n;{}])+\n){0,8}?(?:(?:(?!=>)[^\n;{}])*|[ \t]*\)[^\n{}]*)\{[ \t]*$))
        \.go$  control block without a blank line above it  [^\s{(\[,=>|&:][ \t]*\n(?P<at>[ \t]*(?:if|for|switch|select)\b(?![ \t]*(?:(?:[:+\-*/%&|^]|<<|>>|&\^)?=|,|\.))(?:[^\n]*\{[ \t]*$|(?![ \t]*(?::|\+\+|--|<)|[(\[]|(?<=for)[ \t]+(?:[A-Z]|dyn\b|[a-z_]\w*::|(?:[&*(\[]|fn\b)(?![^\n]*\bin\b)|\w+[ \t]*$))(?:(?!=>)[^\n;{}])*\n(?:(?:(?!=>)[^\n;{}])+\n){0,8}?(?:(?:(?!=>)[^\n;{}])*|[ \t]*\)[^\n{}]*)\{[ \t]*$))
        \.py$  control block without a blank line above it  [^\s:(\[,\\][ \t]*\n(?P<at>(?P<pad>[ \t]*)(?:if|for|while|try|with|match)\b(?:[^\n]*:[ \t]*$|[^\n]*[(\[][ \t]*\n(?:(?P=pad)[ \t]+[^\n]*\n){1,8}?(?P=pad)[)\]][^\n]*:[ \t]*$))
        \.(?:vue|[jt]sx?|[mc]js)$  control block without a blank line above it  [^\s{:(\[,][ \t]*\n(?P<at>[ \t]*(?:if|for|while|switch|try|do)\b\s*[({])
        \.php$  memoised pipeline (resolve it in a named method, keep ??= on one line)  (?P<at>\?\?=)[^\n]*\n\s*->
        PHP$  throwable parameter (pass the message or what the callee needs)  \bfunction\s+(?!(?:failed|report|render|shouldReport|shouldntReport|renderForConsole|prepareException|convertExceptionToResponse|unauthenticated|invalid|invalidJson|context)\b)\w+\s*\((?:[^()]|\(NESTED\))*?(?:(?<=\()|[,|])\s*\??\\?(?:[\w\\]*\\)?(?:Throwable|\w*Exception|Error|TypeError|ValueError|ArgumentCountError)\s+(?P<at>\$)
        Action\.php$  more than 2 Actions injected (move the orchestration to the caller)  (?P<at>\bfunction\s+__construct\s*\((?:NESTED\b\w+Action\s+\$){3}NESTED\))
        Test\.php$  helper or dataset above a test (move it below the last test)  ^(?P<at>function\s+\w|dataset\()(?=[\s\S]*^(?:it|test|describe)\()
        """,
    ):
        for found in re.finditer(pattern, file.lexed.code, re.MULTILINE):
            first, last = (file.line_at(offset) for offset in found.span("at"))

            if file.has_added(first, last):
                yield first, message


def new_file_patterns(file: SourceFile) -> Iterator[Hit]:
    for message, required in rows_for(
        file,
        r"""
        (?:^|/)(?i:utils|services|common|helpers)/[^/]+$  new file in a utils/services/common/helpers folder (put it with its feature)  (?!)
        PHP$  new file without declare(strict_types=1)  \A(?!<\?php)|declare\s*\(\s*strict_types\s*=\s*1\s*\)
        \.(?:sh|bash)$  new shell script without set -euo pipefail  ^\s*set\s+-(?=[A-Za-z]*e)(?=[A-Za-z]*u)[A-Za-z]*(?:o|\s+-o)\s+pipefail\b
        \.vue$  template before script (put <script setup> first)  \A(?!(?:(?!^<script)[\s\S])*^<template[\s\S]*^<script)
        """,
    ):
        if not re.search(required, file.source, re.MULTILINE) and file.is_new:
            yield 1, message
