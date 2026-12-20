import re
from collections.abc import Iterator

from style_rules.patterns import rows_for
from style_rules.source import Hit, SourceFile


def spanning_patterns(file: SourceFile) -> Iterator[Hit]:
    for message, pattern in rows_for(
        file,
        r"""
        \.php$  control block without a blank line above it (add one)  (?<!<\?ph)[^\s{:][ \t]*\n(?P<at>[ \t]*(?:if|foreach|for|while|switch|try|do)\b\s*[({])
        \.rs$  control block without a blank line above it (add one)  [^\s{(\[,=>|&:][ \t]*\n(?P<at>[ \t]*(?:if|for|while|loop|match)\b(?![ \t]*(?:(?:[:+\-*/%&|^]|<<|>>|&\^)?=|,|\.))(?:[^\n]*\{[ \t]*$|(?![ \t]*(?::|\+\+|--|<)|[(\[]|(?<=for)[ \t]+(?:[A-Z]|dyn\b|[a-z_]\w*::|(?:[&*(\[]|fn\b)(?![^\n]*\bin\b)|\w+[ \t]*$))(?:(?!=>)[^\n;{}])*\n(?:(?:(?!=>)[^\n;{}])+\n){0,8}?(?:(?:(?!=>)[^\n;{}])*|[ \t]*\)[^\n{}]*)\{[ \t]*$))
        \.go$  control block without a blank line above it (add one)  [^\s{(\[,=>|&:][ \t]*\n(?P<at>[ \t]*(?:if|for|switch|select)\b(?![ \t]*(?:(?:[:+\-*/%&|^]|<<|>>|&\^)?=|,|\.))(?:[^\n]*\{[ \t]*$|(?![ \t]*(?::|\+\+|--|<)|[(\[]|(?<=for)[ \t]+(?:[A-Z]|dyn\b|[a-z_]\w*::|(?:[&*(\[]|fn\b)(?![^\n]*\bin\b)|\w+[ \t]*$))(?:(?!=>)[^\n;{}])*\n(?:(?:(?!=>)[^\n;{}])+\n){0,8}?(?:(?:(?!=>)[^\n;{}])*|[ \t]*\)[^\n{}]*)\{[ \t]*$))
        \.py$  control block without a blank line above it (add one)  [^\s:(\[,\\][ \t]*\n(?P<at>(?P<pad>[ \t]*)(?:if|for|while|try|with|match)\b(?:[^\n]*:[ \t]*$|[^\n]*[(\[][ \t]*\n(?:(?P=pad)[ \t]+[^\n]*\n){1,8}?(?P=pad)[)\]][^\n]*:[ \t]*$))
        \.(?:vue|[jt]sx?|[mc]js)$  control block without a blank line above it (add one)  [^\s{:(\[,][ \t]*\n(?P<at>[ \t]*(?:if|for|while|switch|try|do)\b\s*[({])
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
        PHP$  new file without declare(strict_types=1) (add it below <?php)  \A(?!<\?php)|declare\s*\(\s*strict_types\s*=\s*1\s*\)
        \.(?:sh|bash)$  new shell script without set -euo pipefail (add it below the shebang)  ^\s*set\s+-(?=[A-Za-z]*e)(?=[A-Za-z]*u)[A-Za-z]*(?:o|\s+-o)\s+pipefail\b
        \.vue$  template before script (put <script setup> first)  \A(?!(?:(?!^<script)[\s\S])*^<template[\s\S]*^<script)
        """,
    ):
        if not re.search(required, file.source, re.MULTILINE) and file.is_new:
            yield 1, message
