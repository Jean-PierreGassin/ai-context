import hashlib
import pathlib
import sys
from dataclasses import dataclass

import changes
from changes import added_lines, merge_base, repository, root_of, untracked_lines
from style_rules import functions, layout, lines, patterns, values
from style_rules.source import SourceFile

EXCERPT_LENGTH = 100
RULES = (
    patterns.line_patterns,
    patterns.spanning_patterns,
    patterns.new_file_patterns,
    lines.comments,
    lines.base_test_case,
    lines.long_lines,
    lines.several_ternaries,
    lines.screaming_constants,
    functions.deep_nesting,
    functions.long_functions,
    functions.else_after_exit,
    functions.many_returns,
    functions.logs_in_execute,
    functions.counters_on_models,
    functions.single_use_locals,
    values.unnamed_literals,
    values.single_use_constants,
    layout.packed_json,
)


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
        return f"{self.id} {self.path}:{self.line} {self.message}: {self.excerpt[:EXCERPT_LENGTH]}"


def trunk(repo: str) -> str:
    try:
        return merge_base(repo)
    except SystemExit:
        return "HEAD"


def file_findings(file: SourceFile) -> set[Finding]:
    hits = {} if file.is_generated else {hit for rule in RULES for hit in rule(file)}

    return {Finding(file.path, number, message, file.lines[number - 1].strip()) for number, message in hits}


def findings(repo: str, lines: dict[str, dict[int, str]], base: str = "") -> list[Finding]:
    root = root_of(repo)
    start = base or trunk(root)
    paths = [path for path, added in lines.items() if added and (pathlib.Path(root) / path).is_file()]

    return sorted(finding for path in paths for finding in file_findings(SourceFile(root, start, path, lines[path])))


def allowed(repo: str) -> dict[str, str]:
    prefix = f"{repository(root_of(repo))} "
    entries = [entry.removeprefix(prefix) for entry in changes.setting("style-allowed") if entry.startswith(prefix)]

    return {entry.split()[0]: entry.partition(" ")[2] for entry in entries if entry.split()}


def allow(repo: str, finding: str, reason: str) -> None:
    path = changes.SETTINGS / "style-allowed"
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("a") as file:
        file.write(f"{repository(root_of(repo))} {finding} {reason}\n")


def open_findings(repo: str, lines: dict[str, dict[int, str]], base: str = "") -> list[str]:
    exceptions = allowed(repo)

    return [str(finding) for finding in findings(repo, lines, base) if finding.id not in exceptions]


def on_branch(repo: str, base: str) -> list[str]:
    return open_findings(repo, added_lines(repo, base) | untracked_lines(repo), base)


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["allow"]:
        _, identity, *reason = [*arguments, ""]

        if not identity or not " ".join(reason).strip():
            raise SystemExit("usage: style.py allow <id> <reason>")

        allow(".", identity, " ".join(reason).strip())
        return 0

    repo = arguments[0] if arguments else "."
    found = on_branch(repo, merge_base(repo, *arguments[1:2]))
    print("\n".join(found) or "no findings")

    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
