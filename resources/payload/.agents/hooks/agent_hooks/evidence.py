from __future__ import annotations

import fnmatch
import functools
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agent_hooks import andon, edits, event, locations, patterns, repository, shell, transcript
from agent_hooks.reported_once import ReportedOnce
from agent_hooks.transcript import ToolCall, Transcript

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
DOCS = ["*.md", "*.mdx", "*.rst", "*.adoc", "*.txt", "*/docs/*", "*/license*", "*/changelog*"]
TESTS = ["*/test/*", "*/tests/*", "*/spec/*", "*/__tests__/*", "*_test.*", "*.test.*", "*.spec.*", "*/test_*.py", "*_spec.rb"]
CASED_TESTS = ["*Test.php"]
CONFIG = ["*." + extension for extension in ("json", "yaml", "yml", "toml", "ini", "cfg", "conf", "lock")]
CONFIG_NAMES = [".env*", ".*rc", ".*ignore", ".gitattributes", ".gitmodules", ".editorconfig", ".tool-versions", ".node-version", ".python-version"]
UI = [
    *("*." + extension for extension in ("vue", "svelte", "jsx", "tsx", "css", "scss", "sass", "less", "html", "htm", "twig", "erb", "hbs", "njk", "liquid")),
    *("*/" + folder + "/*" for folder in ("views", "templates", "components", "pages", "layouts")),
]
VISUAL_TOOLS = r"screenshot|proof|capture"
DATA_TOOLS = r"^mcp__.*(?:sql|database|navigate|http|(?:run|execute)_?query)"
DATA_COMMANDS = r"\b(?:artisan|manage\.py|rake|tinker|verify-http\.py|verify-cli\.py)\b|\brails (?:runner|r)\b"
CLIENTS = {"curl", "wget", "xh", "http", "https", "mysql", "psql", "sqlite3", "mongosh", "mongo", "redis-cli", "duckdb", "clickhouse-client", "sqlcmd"}
INTERPRETERS = {"sh", "bash", "zsh", "python", "python3", "node", "php", "ruby", "perl", "deno", "bun", "tsx", "ts-node", "go", "cargo", "java", "npx"}
PACKAGE_RUNNERS = {"npm", "pnpm", "yarn", "bun"}
PACKAGE_RUN_VERBS = {"run", "run-script", "exec", "dlx"}
WRAPPERS = {"timeout", "nice", "caffeinate", "nohup", "time", "env", "command", "exec", "xargs", "sudo"}
LINTERS = {"eslint", "phpstan", "pint", "rector", "ruff", "mypy", "tsc", "vue-tsc", "prettier", "shellcheck", "black", "flake8", "stylelint", "rubocop", "golangci-lint", "biome", "php-cs-fixer"}
TEST_RUNNERS = {"pest", "phpunit", "pytest", "jest", "vitest", "mocha", "rspec", "cypress"}
TEST_VERB = re.compile(r"^(?:test|tests|spec)(?::[\w:-]+)?$")
TEST_POSITIONS = 3
TEXT_TOOLS = {"grep", "rg", "ag", "echo", "printf", "cat", "sed", "awk", "git", "head", "tail", "less", "jq", "ls", "find"}
SYNTAX_CHECK_FLAGS = {"php": {"-l", "--syntax-check"}, "node": {"-c", "--check"}, "ruby": {"-c"}, "perl": {"-c"}, "sh": {"-n"}, "bash": {"-n"}, "zsh": {"-n"}}
SYNTAX_CHECK_MODULES = {"py_compile", "compileall"}
NOT_PRODUCING = TEXT_TOOLS | {"stat", "file", "du", "open", "identify", "exiftool", "mdls", "wc", "test", "cp", "mv", "ln", "sort", "uniq", "xargs", "basename", "dirname", "realpath"}
NOT_RUNTIME_SCRIPTS = re.compile(r"\b(?:lint|format|fmt|typecheck|type-check|check|build|test|dev|serve|start|watch|preview)\b")
IMAGE = re.compile(r"[\w.@~+-]+\.(?:png|jpe?g|gif|webp)\b", re.IGNORECASE)
SCREENSHOT_WORD = re.compile(r"screen ?shot|captured?\b", re.IGNORECASE)
TOKEN_SEPARATORS = re.compile(r"[\s'\"`=,;()]+")
SHORTEST_TOKEN = 4
FILES_NAMED = 3
PACKAGE_RUN_OPERANDS = 2
IN_PLACE_FLAG = re.compile(r"^-[a-hj-zA-HJ-Z]*i[\w.]*$|^--in-place\b")
EVIDENCE_LINE_PARTS = 3
NEEDS = {"ui": "visual", "behaviour": "runtime"}


@dataclass(frozen=True)
class Patterns:
    ui: list[str]
    visual: re.Pattern[str]
    data_tools: re.Pattern[str]
    data_commands: re.Pattern[str]


@dataclass(frozen=True)
class Gap:
    root: str
    kind: str
    file: str
    edit: str


@dataclass(frozen=True)
class Assessment:
    gaps: list[Gap]
    evidence: list[ToolCall]
    state: str


def load_patterns() -> Patterns:
    config = locations.config_file("verify-changes")
    lines = config.read_text().splitlines() if config.is_file() else []
    configured: dict[str, list[str]] = {"ui": [], "visual": [], "data-tool": [], "data-command": []}

    for line in lines:
        parts = line.split(None, EVIDENCE_LINE_PARTS - 1)

        if len(parts) == EVIDENCE_LINE_PARTS and parts[0] == "evidence" and parts[1] in configured:
            configured[parts[1]].append(parts[2].strip())

    def combined(default: str, kind: str) -> re.Pattern[str]:
        valid = [pattern for pattern in configured[kind] if patterns.is_valid_pattern(pattern)]

        return re.compile("|".join([default, *valid]), re.IGNORECASE)

    return Patterns(
        UI + configured["ui"], combined(VISUAL_TOOLS, "visual"), combined(DATA_TOOLS, "data-tool"), combined(DATA_COMMANDS, "data-command")
    )


def matches(relative_path: str, globs: list[str]) -> bool:
    path = "/" + relative_path.lower()

    return any(fnmatch.fnmatchcase(path, glob.lower()) for glob in globs)


def file_kind(relative_path: str, found_patterns: Patterns) -> str:
    name = os.path.basename(relative_path).lower()
    is_test = matches(relative_path, TESTS) or any(fnmatch.fnmatchcase(relative_path, glob) for glob in CASED_TESTS)
    is_config = matches(relative_path, CONFIG) or any(fnmatch.fnmatchcase(name, glob) for glob in CONFIG_NAMES)
    kinds = [("docs", matches(relative_path, DOCS)), ("tests", is_test), ("config", is_config), ("ui", matches(relative_path, found_patterns.ui))]

    return next((kind for kind, matched in kinds if matched), "behaviour")


def edited_file(call: ToolCall) -> str:
    if call.name not in EDIT_TOOLS:
        return ""

    return str(call.tool_input.get("file_path") or call.tool_input.get("notebook_path") or "")


@functools.cache
def repository_root(path: str) -> str:
    directory = edits.nearest_existing_directory(path)

    return repository.toplevel(directory) if directory else ""


def call_text(call: ToolCall) -> str:
    return json.dumps(call.tool_input)


def unwrapped(words: list[str]) -> list[str]:
    remaining = list(words)

    while remaining and remaining[0] in WRAPPERS:
        remaining.pop(0)

        while remaining and (remaining[0].startswith("-") or remaining[0].isdigit() or "=" in remaining[0]):
            remaining.pop(0)

    return remaining


def is_package_run_on_input(arguments: list[str]) -> bool:
    operands = [argument for argument in arguments if not argument.startswith("-")]

    return len(operands) > PACKAGE_RUN_OPERANDS and operands[0] in PACKAGE_RUN_VERBS and not NOT_RUNTIME_SCRIPTS.search(operands[1])


def is_test_run(words: list[str]) -> bool:
    leading = [word for word in words if not word.startswith("-")][:TEST_POSITIONS]

    return any(os.path.basename(word) in TEST_RUNNERS for word in leading) or any(TEST_VERB.match(word) for word in leading[1:])


def is_syntax_check(program: str, arguments: list[str]) -> bool:
    flags = SYNTAX_CHECK_FLAGS.get(program.rstrip("0123456789."), set())

    return any(argument in flags for argument in arguments) or program.startswith("python") and any(argument in SYNTAX_CHECK_MODULES for argument in arguments)


def names_changed_file(word: str, changed_paths: set[str]) -> bool:
    cleaned = word.removeprefix("./")

    if "/" not in cleaned:
        return any(os.path.basename(path) == cleaned for path in changed_paths)

    return any(cleaned == path or cleaned.endswith("/" + path) or path.endswith("/" + cleaned) for path in changed_paths)


def is_runtime_command(words: list[str], found_patterns: Patterns, changed_paths: set[str]) -> bool:
    if not words:
        return False

    program = os.path.basename(words[0])
    leading = [word for word in words if not word.startswith("-")][:TEST_POSITIONS]

    if program in CLIENTS:
        return True

    if program in TEXT_TOOLS or is_syntax_check(program, words[1:]) or is_test_run(words) or any(os.path.basename(word) in LINTERS for word in leading):
        return False

    if found_patterns.data_commands.search(" ".join(words)):
        return True

    operands = [word for word in words[1:] if not word.startswith("-")]
    runs_a_file = program in INTERPRETERS and bool(operands) and operands[0] not in PACKAGE_RUN_VERBS

    if program in PACKAGE_RUNNERS and not runs_a_file:
        return is_package_run_on_input(words[1:])

    if any(IN_PLACE_FLAG.match(word) for word in words[1:]):
        return False

    is_runner = program in INTERPRETERS or names_changed_file(words[0], changed_paths)

    return is_runner and any(names_changed_file(word, changed_paths) for word in words)


def is_runtime(call: ToolCall, found_patterns: Patterns, changed_paths: set[str]) -> bool:
    command = call.tool_input.get("command")

    if not isinstance(command, str):
        return bool(found_patterns.data_tools.search(call.name))

    simple_commands = shell.commands(command)

    return any(is_runtime_command(unwrapped(simple.words), found_patterns, changed_paths) for simple in simple_commands)


def is_visual_tool(call: ToolCall, found_patterns: Patterns) -> bool:
    action = call.tool_input.get("action")

    return bool(found_patterns.visual.search(call.name)) or isinstance(action, str) and bool(found_patterns.visual.search(action))


def visual_calls(calls: list[ToolCall], found_patterns: Patterns) -> list[ToolCall]:
    produced: set[str] = set()
    found = []

    for call in calls:
        images = {name.lower() for name in IMAGE.findall(call_text(call))}

        if is_visual_tool(call, found_patterns) or call.name == "Read" and images and images <= produced:
            found.append(call)

        if images and produces_files(call):
            produced.update(images)

    return found


def produces_files(call: ToolCall) -> bool:
    command = call.tool_input.get("command")

    if not isinstance(command, str):
        return False

    programs = [os.path.basename(simple.words[0]) for simple in shell.commands(command) if simple.words]

    return any(program not in NOT_PRODUCING for program in programs)


def last_edits(calls: list[ToolCall], found_patterns: Patterns, root_of: Callable[[str], str]) -> tuple[dict[tuple[str, str], tuple[int, str, str]], set[str]]:
    last = {}
    changed_paths = set()

    for index, call in enumerate(calls):
        path = edited_file(call)
        root = root_of(path) if path else ""

        if not root:
            continue

        relative_path = os.path.relpath(os.path.realpath(path), os.path.realpath(root))
        kind = file_kind(relative_path, found_patterns)

        if kind in NEEDS:
            last[(root, kind)] = (index, relative_path, call.identifier)

        if kind == "behaviour":
            changed_paths.add(relative_path)

    return last, changed_paths


def assess(found: Transcript, found_patterns: Patterns, root_of: Callable[[str], str] = repository_root) -> Assessment:
    last, changed_paths = last_edits(found.calls, found_patterns, root_of)
    gaps = []
    evidence: dict[str, ToolCall] = {}

    for (root, kind), (index, relative_path, identifier) in sorted(last.items()):
        later = found.calls[index + 1 :]
        counted = visual_calls(later, found_patterns) if kind == "ui" else [call for call in later if is_runtime(call, found_patterns, changed_paths)]
        evidence.update((call.identifier, call) for call in counted)

        if not counted:
            gaps.append(Gap(root, kind, relative_path, identifier))

    state = " ".join(root + ":" + kind + ":" + identifier for (root, kind), (_index, _path, identifier) in sorted(last.items()))

    return Assessment(gaps, list(evidence.values()), state)


def answers_question(found: Transcript) -> bool:
    if not found.prompts or not found.prompts[-1].text.endswith("?"):
        return False

    asked_at = found.prompts[-1].position

    return not any(edited_file(call) for call in found.calls if call.position > asked_at)


def citation_tokens(call: ToolCall) -> set[str]:
    words = TOKEN_SEPARATORS.split(str(call.tool_input.get("command") or " ".join(str(value) for value in call.tool_input.values())))

    return {word for word in words if len(word) >= SHORTEST_TOKEN and not word.startswith("-")}


def is_cited(message: str, evidence: list[ToolCall], found_patterns: Patterns) -> bool:
    spans = [message[start:end] for start, end in andon.markdown_code_spans(message)]
    tokens = {token for call in evidence for token in citation_tokens(call)}
    images = {image.lower() for call in evidence for image in IMAGE.findall(call_text(call))}
    named_in_text = any(token in message for token in tokens if "/" in token)
    is_tool_capture = any(is_visual_tool(call, found_patterns) and not IMAGE.search(call_text(call)) for call in evidence)

    if any(token in span for span in spans for token in tokens) or named_in_text or any(image in message.lower() for image in images):
        return True

    return is_tool_capture and bool(SCREENSHOT_WORD.search(message))


def named_files(gaps: list[Gap], kind: str, working_root: str) -> str:
    files = [("" if gap.root == working_root else repository.repository_name(gap.root) + "/") + gap.file for gap in gaps if gap.kind == kind]
    shown = ", ".join("`" + file + "`" for file in files[:FILES_NAMED])

    return shown + (" and " + str(len(files) - FILES_NAMED) + " more" if len(files) > FILES_NAMED else "")


def missing_report(claims: list[str], gaps: list[Gap], working_root: str) -> str:
    quoted_claims = ", ".join('"' + claim + '"' for claim in claims)
    questions = []
    citations = []

    if any(gap.kind == "ui" for gap in gaps):
        citations.append("the screenshot's path")
        questions.append(
            "For " + named_files(gaps, "ui", working_root) + ": did you open the page it changes from its worktree and take a screenshot as proof?"
        )

    if any(gap.kind == "behaviour" for gap in gaps):
        citations.append("the command and what it returned")
        questions.append(
            "For "
            + named_files(gaps, "behaviour", working_root)
            + ": did you run it against real data, by calling its endpoint, running its command or querying the database?"
            " Tests and linters alone do not count."
        )

    return (
        "You said it works (" + quoted_claims + "), but nothing after your last edit proves it. "
        + " ".join(questions)
        + " Do that, then cite what you saw in your reply: "
        + ", and ".join(citations)
        + "."
    )


def cite_report(claims: list[str]) -> str:
    quoted_claims = ", ".join('"' + claim + '"' for claim in claims)

    return (
        "You said it works (" + quoted_claims + ") without showing the proof. "
        "Cite it in your reply: the screenshot's path, or the real-data command you ran and what it returned."
    )


def report(hook_event: dict[str, Any], claims: list[str], message: str) -> str:
    found = transcript.read(str(hook_event.get("transcript_path") or ""))
    found_patterns = load_patterns()
    assessment = assess(found, found_patterns)

    if not assessment.state:
        return ""

    reported = ReportedOnce("verify-changes", event.session_name(hook_event))
    cwd = str(hook_event.get("cwd") or "")
    working_root = repository.toplevel(cwd) if cwd and os.path.isdir(cwd) else ""

    if assessment.gaps:
        keys = {"evidence " + gap.root + ":" + gap.kind + ":" + gap.edit: gap for gap in assessment.gaps}
        new_gaps = [keys[key] for key in reported.keep_new(list(keys), len(keys))]

        return missing_report(claims, new_gaps, working_root) if new_gaps else ""

    if is_cited(message, assessment.evidence, found_patterns) or not reported.is_first("evidence-cite " + assessment.state):
        return ""

    return cite_report(claims)
