import hashlib
import pathlib
import sys
from dataclasses import dataclass

from changes import merge_base, root_of
from report import changed
from style_rules import (
    arguments,
    functions,
    layout,
    lines,
    models,
    names,
    parameters,
    patterns,
    placement,
    returns,
    spans,
    sql,
    values,
)
from style_rules.source import SourceFile


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    line: int
    message: str
    excerpt: str

    @property
    def id(self) -> str:
        length = 8

        return hashlib.sha1(f"{self.path}{self.message}{self.excerpt}".encode()).hexdigest()[:length]

    def __str__(self) -> str:
        return f"{self.id} {self.path}:{self.line} {self.message}: {self.excerpt[:100]}"


def trunk(repo: str) -> str:
    try:
        return merge_base(repo)
    except SystemExit:
        return "HEAD"


def file_findings(file: SourceFile) -> set[Finding]:
    rules = (
        patterns.line_patterns,
        spans.spanning_patterns,
        spans.new_file_patterns,
        lines.comments,
        lines.base_test_case,
        lines.long_lines,
        lines.several_ternaries,
        lines.screaming_constants,
        lines.boolean_names,
        names.generic_names,
        functions.deep_nesting,
        functions.long_functions,
        functions.else_after_exit,
        returns.many_returns,
        parameters.many_parameters,
        arguments.unnamed_arguments,
        returns.wide_returns,
        functions.logs_in_execute,
        functions.counters_on_models,
        models.methods_on_models,
        functions.single_use_locals,
        values.unnamed_literals,
        values.single_use_constants,
        layout.packed_json,
        placement.database_unit_tests,
        placement.unmirrored_tests,
        placement.generic_folders,
        sql.trim_mismatches,
    )
    hits = {} if file.is_generated else {hit for rule in rules for hit in rule(file)}

    return {Finding(file.real, number, message, file.lines[number - 1].strip()) for number, message in hits}


def findings(repo: str, lines: dict[str, dict[int, str]], base: str = "") -> list[Finding]:
    root = root_of(repo)
    start = base or trunk(root)
    paths = [path for path, added in lines.items() if added and (pathlib.Path(root) / path).is_file()]

    return sorted(finding for path in paths for finding in file_findings(SourceFile(root, start, path, lines[path])))


def open_findings(repo: str, lines: dict[str, dict[int, str]], base: str = "") -> list[str]:
    return [str(finding) for finding in findings(repo, lines, base)]


def on_branch(repo: str, base: str) -> list[str]:
    return open_findings(repo, changed(repo, base), base)


def main(arguments: list[str]) -> int:
    repo = arguments[0] if arguments else "."
    found = on_branch(repo, merge_base(repo, *arguments[1:2]))
    print("\n".join(found) or "no findings")

    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
