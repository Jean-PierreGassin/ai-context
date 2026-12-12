from __future__ import annotations

import re
from collections.abc import Iterator

from style_rules.lexer import collapsed
from style_rules.source import Hit, SourceFile


def nested_parentheses(depth: int) -> str:
    return rf"(?:[^()]|\({nested_parentheses(depth - 1)}\))*" if depth else "[^()]*"


NESTED = nested_parentheses(depth=4)

LINKED_CALLS = rf"\??->\w+\({NESTED}\)\??->"
STATIC_CALL_THEN_LINK = rf"\b(?:[A-Z]\w*|self|static)::(?!query\(\)|factory\()\w+\({NESTED}\)\??->\w+"
PROPERTY_THEN_CALL = r"(?:\$\w+|\))(?:\??->\w+){2,}\s*\("
CHAIN = f"{LINKED_CALLS}|{STATIC_CALL_THEN_LINK}|{PROPERTY_THEN_CALL}"
NOT_A_CALL = (
    r"(?:and|array|case|catch|echo|else|elseif|fn|for|foreach|function|if|include|list|match|or|print|require|return"
    r"|switch|throw|use|while|xor|yield)\b|\d"
)
CALL = rf"(?<![\w\\])(?!{NOT_A_CALL})[\w\\]+\s*\("
STILL_INSIDE = rf"(?:[^()]|\({NESTED}\)|\((?!{NESTED}\))|\((?=[^()]*\bnew\s))*?"
SOLE_SIMPLE_NEW = r"(?<=\w\()new\s+[\w\\]+(?:\(\s*(?:[\w$:>.-]|'[^']*'|\"[^\"]*\")*\s*\))?\s*\)"
NESTED_NEW = rf",\s*new\s|{CALL}{STILL_INSIDE}\b(?!{SOLE_SIMPLE_NEW})new\s"
MERGE_INTO_ITSELF = r"(\$[\w>-]+)\s*=\s*array_merge\(\s*\1\s*,"
BROKEN_AFTER_FIRST = r"\(\s*[^\s(,][^(]*,$"
SEVERAL_ARGUMENTS = r"^(?!.*=>)[^,()\[\]{}]*,.+,$"
TERNARY = r"\?:|(?:^|\s)\?\s"
CONCATENATION = r"[\"']\s*\.\s*\$|\$\w+(?:\??->\w+|\[[^\]]*\])*\s*\.\s*[\"']"
GENERIC_NAME = r"^\s*\$(?:data|result|item|value|handler|manager)\s*=(?![=>])"
MODEL = r"\bclass\s+\w+\s+extends\s+\\?(?:[\w\\]*\\)?(?:Model|Authenticatable|Pivot|MorphPivot)\b"
LOOSE_SEARCH = rf"\b(?:in_array|array_search)\((?!{NESTED}(?:strict:|,\s*true\s*\))){NESTED}\)"
UNCHECKED_JSON = rf"\bjson_(?:de|en)code\((?!{NESTED}JSON_THROW_ON_ERROR){NESTED}\)"
VAGUE_BOOLEAN = r"\bbool\s+\$(?!(?:is|has|can|should|was|will)(?:[A-Z0-9_]|\b))\w+"
REQUEST_PATH = r"\b(?:get|post|put|patch|delete|options)(?:Json)?\(\s*['\"]/[^'\"]"
BRACELESS_IF = rf"^\s*(?:\}}\s*else\s+)?if\s*\({NESTED}\)\s*[^\s{{]"

CROWDED_CONTROL = r"(?<!<\?ph)[^\s{:][ \t]*\n(?P<at>[ \t]*(?:if|foreach|for|while|switch|try|do)\b\s*[({])"
MEMOISED_PIPELINE = r"(?P<at>\?\?=)[^\n]*\n\s*->"
THROWABLE_HOOK = (
    r"(?:failed|report|render|shouldReport|shouldntReport|renderForConsole|prepareException"
    r"|convertExceptionToResponse|unauthenticated|invalid|invalidJson|context)\b"
)
THROWABLE = r"\??\\?(?:[\w\\]*\\)?(?:Throwable|\w*Exception|Error|TypeError|ValueError|ArgumentCountError)\s+"
THROWABLE_PARAMETER = (
    rf"\bfunction\s+(?!{THROWABLE_HOOK})\w+\s*\((?:[^()]|\({NESTED}\))*?(?:(?<=\()|[,|])\s*{THROWABLE}(?P<at>\$)"
)
INJECTED_ACTIONS = rf"\bfunction\s+__construct\s*\((?:{NESTED}\b\w+Action\s+\$){{3}}{NESTED}\)"
PEST_HELPER = r"^(?P<at>function\s+\w|dataset\()(?=[\s\S]*^(?:it|test|describe)\()"

STRICT_TYPES = r"\A(?!<\?php)|declare\s*\(\s*strict_types\s*=\s*1\s*\)"
STRICT_MODE = r"^\s*set\s+-(?=[A-Za-z]*e)(?=[A-Za-z]*u)[A-Za-z]*(?:o|\s+-o)\s+pipefail\b"
SCRIPT_FIRST = r"\A(?!(?:(?!^<script)[\s\S])*^<template[\s\S]*^<script)"
NEVER = r"(?!)"

PHP, PHP_CODE, PHP_TEST, PHP_ACTION = r"\.php$", r"(?<!\.blade)\.php$", r"Test\.php$", r"Action\.php$"
CATCH_ALL_FOLDER = r"(?:^|/)(?i:utils|services|common|helpers)/[^/]+$"
LINE_RULES = (
    (PHP, "code", CHAIN, "chain with more than one link on a line"),
    (PHP, "code", NESTED_NEW, "new inside an argument list (hoist it unless it is the sole, simple argument)"),
    (PHP, "code", r"->forceFill\(", "forceFill (use update([...]))"),
    (PHP, "code", MERGE_INTO_ITSELF, "array_merge into itself (collect the pieces, merge once after the loop)"),
    (PHP, "collapsed", BROKEN_AFTER_FIRST, "call broken after its first argument (one argument per line)"),
    (PHP, "collapsed", SEVERAL_ARGUMENTS, "several arguments on one line of a broken call"),
    (PHP_CODE, "code", TERNARY, "ternary (use ??, match or a guard)"),
    (PHP_CODE, "code", CONCATENATION, "concatenation (interpolate)"),
    (PHP_CODE, "code", GENERIC_NAME, "generic name (name what it holds)"),
    (PHP_CODE, "code", rf"\bfinal\b.*{MODEL}", "final on an Eloquent model (models stay extendable)"),
    (PHP_CODE, "code", LOOSE_SEARCH, "in_array or array_search without strict: true"),
    (PHP_CODE, "code", UNCHECKED_JSON, "json_decode or json_encode without JSON_THROW_ON_ERROR"),
    (PHP_CODE, "code", VAGUE_BOOLEAN, "boolean name without is/has/can/should/was/will (name the yes-or-no question)"),
    (PHP_TEST, "code", r"\bMockery::on\(", "Mockery::on (use withArgs() or Mockery::capture())"),
    (PHP_TEST, "code", r"\bsetTestNow\(", "setTestNow (use freezeTime() and travel())"),
    (PHP_TEST, "text", REQUEST_PATH, "hardcoded path in a request (use route())"),
    (r"\.(?:vue|[jt]sx?|[mc]js)$", "code", BRACELESS_IF, "if without braces"),
    (r"\.vue$", "code", r"^\s*<style", "SFC <style> block (use utilities or design-system components)"),
)
SPANNING_RULES = (
    (PHP, CROWDED_CONTROL, "control block without a blank line above it"),
    (PHP, MEMOISED_PIPELINE, "memoised pipeline (resolve it in a named method, keep ??= on one line)"),
    (PHP_CODE, THROWABLE_PARAMETER, "throwable parameter (pass the message or what the callee needs)"),
    (PHP_ACTION, INJECTED_ACTIONS, "more than 2 Actions injected (move the orchestration to the caller)"),
    (PHP_TEST, PEST_HELPER, "helper or dataset above a test (move it below the last test)"),
)
NEW_FILE_RULES = (
    (CATCH_ALL_FOLDER, NEVER, "new file in a utils/services/common/helpers folder (put it with its feature)"),
    (PHP_CODE, STRICT_TYPES, "new file without declare(strict_types=1)"),
    (r"\.(?:sh|bash)$", STRICT_MODE, "new shell script without set -euo pipefail"),
    (r"\.vue$", SCRIPT_FIRST, "template before script (put <script setup> first)"),
)


def line_patterns(file: SourceFile) -> Iterator[Hit]:
    short = "\n".join(collapsed(line.strip()) for line in file.lexed.code.split("\n"))
    views = {"code": file.lexed.code, "text": file.lexed.text, "collapsed": short}

    for scope, view, pattern, message in LINE_RULES:
        if re.search(scope, file.path):
            yield from ((number, message) for number, line in file.added_in(views[view]) if re.search(pattern, line))


def spanning_patterns(file: SourceFile) -> Iterator[Hit]:
    for scope, pattern, message in SPANNING_RULES:
        found = re.finditer(pattern, file.lexed.code, re.MULTILINE) if re.search(scope, file.path) else ()
        spans = [match.span("at" if "at" in match.re.groupindex else 0) for match in found]
        lines = [(file.line_at(start), file.line_at(end)) for start, end in spans]
        yield from ((first, message) for first, last in lines if file.has_added(first, last))


def new_file_patterns(file: SourceFile) -> Iterator[Hit]:
    for scope, required, message in NEW_FILE_RULES:
        if re.search(scope, file.path) and not re.search(required, file.source, re.MULTILINE) and file.is_new:
            yield 1, message
