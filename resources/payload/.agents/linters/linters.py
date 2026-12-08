from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

LINTERS_DIRECTORY = Path(__file__).resolve().parent
SWITCH_VARIABLE = "AGENTS_LINTERS"
PHASE_VARIABLE = "VERIFY_CHANGES_PHASE"
DEFAULT_PHASE = "handoff"
EDIT_BUDGET_SECONDS = 2.0
PHASE_TIMEOUT_SECONDS = {"edit": EDIT_BUDGET_SECONDS, "turn": 100.0, "handoff": 400.0}
PROVISION_TIMEOUT_SECONDS = 30.0
PROVISION_RETRY_SECONDS = 3600
LINTER_FAILED = 2
MAXIMUM_FUNCTION_LINES = 50
MAXIMUM_REPORTED_FINDINGS = 15
EXCERPT_LENGTH = 100
HASH_LENGTH = 16
TIMING_DECIMALS = 3
RUFF_VERSION = "0.14.10"
MINIMUM_ESLINT_MAJOR = 9
MESSAGES = {
    "nesting": "nested {depth} control levels deep, more than 3 (return early or extract a function)",
    "else-after-exit": "else after an early exit (drop the else and dedent its body)",
    "function-length": "function of {length} lines, more than 50 (split it into named steps)",
    "unnamed-literal": "unnamed literal {literal} (name it with a local variable or constant)",
    "braceless-if": "if without braces",
    "return-count": "function with {count} returns, more than 3",
    "ternary": "ternary (use ??, match or a guard)",
    "concatenation": "concatenation (interpolate)",
    "loose-search": "{function} without strict: true",
    "json-without-throw": "{function} without JSON_THROW_ON_ERROR",
    "final-model": "final on an Eloquent model (models stay extendable)",
    "passthrough": "{message}",
}
WITHOUT_EXCERPT = {"return-count", "passthrough"}
SPAN_RULES = {"function-length", "return-count"}
REGEX_PREFIXES = {
    "nesting": ("nested ",),
    "else-after-exit": ("else after an early exit",),
    "function-length": ("function of ",),
    "unnamed-literal": ("unnamed literal ",),
    "braceless-if": ("if without braces",),
    "return-count": ("function with ",),
    "ternary": ("ternary (",),
    "concatenation": ("concatenation (",),
    "loose-search": ("in_array without", "array_search without"),
    "json-without-throw": ("json_decode without", "json_encode without"),
    "final-model": ("final on an Eloquent model",),
}
STRUCTURE_RULES = frozenset({"nesting", "else-after-exit", "function-length", "unnamed-literal"})
PHP_RULES = STRUCTURE_RULES | {"return-count", "ternary", "concatenation", "loose-search", "json-without-throw", "final-model"}
SCRIPT_RULES = STRUCTURE_RULES | {"braceless-if"}
RUST_RULES = frozenset({"else-after-exit", "function-length"})
PYTHON_RULES = frozenset({"else-after-exit"})
DATA_PATTERNS = {
    "depth": re.compile(r"nested (\d+) levels|too deeply \((\d+)\)"),
    "length": re.compile(r"has (\d+) lines|its (\d+) lines|too many lines \((\d+)"),
    "count": re.compile(r"(\d+) returns"),
    "literal": re.compile(r"Unnamed literal (.+?)\.?$"),
    "function": re.compile(r"^(\w+)\(\)"),
    "message": re.compile(r"(.+)"),
}
RULE_DATA = {
    "nesting": ("depth",),
    "function-length": ("length",),
    "return-count": ("count", "length"),
    "unnamed-literal": ("literal",),
    "loose-search": ("function",),
    "json-without-throw": ("function",),
    "passthrough": ("message",),
}
ESLINT_RULES = {
    "personal/control-depth": "nesting",
    "personal/else-after-exit": "else-after-exit",
    "max-lines-per-function": "function-length",
    "personal/unnamed-literal": "unnamed-literal",
    "personal/braceless-if": "braceless-if",
}
RUFF_RULES = {"RET505": "else-after-exit", "RET506": "else-after-exit", "RET507": "else-after-exit", "RET508": "else-after-exit"}
RUFF_SYNTAX_ERRORS = {None, "invalid-syntax", "E999"}
PHPSTAN_RULES = {
    "personal.controlNesting": "nesting",
    "personal.elseAfterExit": "else-after-exit",
    "personal.functionLength": "function-length",
    "personal.unnamedLiteral": "unnamed-literal",
    "personal.returnCount": "return-count",
    "personal.looseSearch": "loose-search",
    "personal.jsonWithoutThrow": "json-without-throw",
    "personal.finalModel": "final-model",
    "personal.ternary": "ternary",
    "personal.concatenation": "concatenation",
}
PHPSTAN_PERSONAL_PREFIX = "personal."
PHPSTAN_PARSE_ERROR = "phpstan.parse"
PHPSTAN_ANALYSED = "personal.analysed"
PHPSTAN_CONFIGURATIONS = ("phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon")
CLIPPY_RULES = {"clippy::redundant_else": "else-after-exit", "clippy::too_many_lines": "function-length"}
REPORTED_OUTPUT_LENGTH = 400


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    data: tuple[tuple[str, str], ...] = ()
    end: int = 0

    def value(self, name: str) -> str:
        return dict(self.data).get(name, "")


@dataclass
class Outcome:
    findings: list[Finding] = field(default_factory=list)
    unchecked: set[str] = field(default_factory=set)
    checked: set[str] | None = None
    failure: str = ""
    is_deferred: bool = False

    def has_checked(self, path: str) -> bool:
        return path not in self.unchecked and (self.checked is None or path in self.checked)


@dataclass(frozen=True)
class Linter:
    name: str
    extensions: tuple[str, ...]
    rules: frozenset[str]
    is_slow: bool
    locate: Callable[[Path], Invocation | None]
    arguments: Callable[[Invocation, list[str]], list[str]]
    parse: Callable[[subprocess.CompletedProcess[str], Invocation, set[str]], Outcome]
    environment: Callable[[Invocation], dict[str, str]] = lambda invocation: {}
    excluded: tuple[str, ...] = ()
    provision: Callable[[], bool] = lambda: True
    is_provisioned: Callable[[], bool] = lambda: True


@dataclass(frozen=True)
class Invocation:
    linter: str
    root: Path
    executable: tuple[str, ...]
    source: str

    @property
    def key(self) -> str:
        return f"{self.linter} {self.source} {self.root}"


@dataclass
class Report:
    findings: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    covered: dict[str, frozenset[str]] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)

    def is_covered(self, path: str, finding: str) -> bool:
        rules = self.covered.get(path, frozenset())
        location = re.match(re.escape(path) + r":\d+ ", finding)
        prefixes = tuple(prefix for rule in rules for prefix in REGEX_PREFIXES.get(rule, ()))

        return bool(location) and bool(prefixes) and finding[location.end() :].startswith(prefixes)


def cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agents" / "linters"


def root_hash(root: Path) -> str:
    return hashlib.sha256(str(root).encode()).hexdigest()[:HASH_LENGTH]


def ancestors(path: Path) -> Iterator[Path]:
    for directory in path.parents:
        yield directory

        if (directory / ".git").exists():
            return


def nearest(path: Path, marker: str) -> Path | None:
    return next((directory for directory in ancestors(path) if (directory / marker).exists()), None)


def project_root(path: Path) -> Path:
    return nearest(path, ".git") or path.parent


def added_line_numbers() -> dict[str, set[int]]:
    numbers: dict[str, set[int]] = defaultdict(set)
    listing_path = os.environ.get("ADDED_LINES", "")

    if not listing_path:
        return numbers

    with open(listing_path) as listing:
        for entry in listing.read().splitlines():
            path, _, number = entry.rpartition(":")

            if path and number.isdigit():
                numbers[path].add(int(number))

    return numbers


def parsed_json(text: str, opening: str) -> object:
    start = text.find(opening)

    if start == -1:
        raise ValueError("no JSON report")

    return json.JSONDecoder().raw_decode(text[start:])[0]


def output_tail(completed: subprocess.CompletedProcess[str]) -> str:
    return (completed.stderr or completed.stdout).strip()[-REPORTED_OUTPUT_LENGTH:]


def message_value(name: str, text: str) -> str:
    match = DATA_PATTERNS[name].search(text)

    return next((group for group in match.groups() if group), "") if match else ""


def finding_from(path: str, line: int, rule: str, text: str, end: int = 0) -> Finding | None:
    data = tuple((name, message_value(name, text)) for name in RULE_DATA.get(rule, ()))

    if not line or not all(value for _name, value in data):
        return None

    if rule in SPAN_RULES and not end:
        end = line + int(dict(data)["length"]) - 1

    return Finding(path, line, rule, data, end)


@contextmanager
def locked(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def timings_path() -> Path:
    return cache_home() / "timings.json"


def load_timings() -> dict[str, float]:
    try:
        return json.loads(timings_path().read_text())
    except (OSError, ValueError):
        return {}


def record_timing(invocation: Invocation, seconds: float) -> None:
    with locked(cache_home() / ".timings.lock"):
        timings = load_timings()
        timings[invocation.key] = round(seconds, TIMING_DECIMALS)
        timings_path().write_text(json.dumps(timings, indent=2, sort_keys=True) + "\n")


def eslint_major(directory: Path) -> int:
    try:
        version = json.loads((directory / "node_modules" / "eslint" / "package.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return 0

    major = str(version).split(".")[0]

    return int(major) if major.isdigit() else 0


def pinned_eslint_directory() -> Path:
    return cache_home() / "eslint"


def pinned_eslint() -> Path:
    return pinned_eslint_directory() / "node_modules" / "eslint" / "bin" / "eslint.js"


def is_eslint_installed() -> bool:
    manifest = LINTERS_DIRECTORY / "eslint" / "package.json"
    installed = pinned_eslint_directory() / "package.json"

    return pinned_eslint().is_file() and installed.is_file() and installed.read_bytes() == manifest.read_bytes()


def install_eslint(directory: Path) -> bool:
    npm = shutil.which("npm") or "npm"
    command = [npm, "install", "--no-audit", "--no-fund", "--ignore-scripts", "--omit=dev", "--no-package-lock", "--loglevel=error"]

    try:
        completed = subprocess.run(command, cwd=directory, capture_output=True, timeout=PROVISION_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False

    return completed.returncode == 0 and pinned_eslint().is_file()


def provision_eslint() -> bool:
    directory = pinned_eslint_directory()
    manifest = LINTERS_DIRECTORY / "eslint" / "package.json"
    failed_marker = directory / ".install-failed"

    with locked(directory / ".install.lock"):
        if is_eslint_installed():
            return True

        if failed_marker.exists() and time.time() - failed_marker.stat().st_mtime < PROVISION_RETRY_SECONDS:
            return False

        shutil.copyfile(manifest, directory / "package.json")
        is_installed = install_eslint(directory)
        failed_marker.unlink(missing_ok=True)

        if not is_installed:
            failed_marker.touch()

        return is_installed


def locate_eslint(path: Path) -> Invocation | None:
    for directory in ancestors(path):
        binary = directory / "node_modules" / ".bin" / "eslint"

        if binary.exists() and eslint_major(directory) >= MINIMUM_ESLINT_MAJOR:
            return Invocation("eslint", directory, (str(binary),), "project")

    node = shutil.which("node")

    if not node or not shutil.which("npm"):
        return None

    root = nearest(path, "package.json") or project_root(path)

    return Invocation("eslint", root, (node, str(pinned_eslint())), "pinned")


def eslint_arguments(invocation: Invocation, files: list[str]) -> list[str]:
    return ["--config", str(LINTERS_DIRECTORY / "eslint" / "eslint.config.mjs"), "--format", "json", "--no-warn-ignored", *files]


def eslint_parse(completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    try:
        results = parsed_json(completed.stdout, "[") if completed.returncode in (0, 1) else None
    except ValueError:
        results = None

    if not isinstance(results, list):
        return Outcome(failure=f"eslint did not report: {output_tail(completed)}")

    outcome = Outcome(checked={os.path.realpath(result.get("filePath", "")) for result in results})

    for result in results:
        path = os.path.realpath(result.get("filePath", ""))

        for message in result.get("messages", []):
            if message.get("fatal"):
                outcome.unchecked.add(path)

            rule = ESLINT_RULES.get(message.get("ruleId") or "", "")
            finding = finding_from(path, int(message.get("line") or 0), rule, str(message.get("message", ""))) if rule else None
            outcome.findings += [finding] if finding else []

    return outcome


def locate_ruff(path: Path) -> Invocation | None:
    root = project_root(path)
    project_ruff = next((directory / ".venv" / "bin" / "ruff" for directory in ancestors(path) if (directory / ".venv" / "bin" / "ruff").exists()), None)

    if project_ruff:
        return Invocation("ruff", root, (str(project_ruff),), "project")

    uvx = shutil.which("uvx")

    return Invocation("ruff", root, (uvx, f"ruff@{RUFF_VERSION}"), "pinned") if uvx else None


def ruff_arguments(invocation: Invocation, files: list[str]) -> list[str]:
    configuration = str(LINTERS_DIRECTORY / "ruff" / "ruff.toml")

    return ["check", "--config", configuration, "--cache-dir", str(cache_home() / "ruff"), "--output-format", "json", "--no-fix", *files]


def ruff_parse(completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    try:
        results = parsed_json(completed.stdout, "[") if completed.returncode in (0, 1) else None
    except ValueError:
        results = None

    if not isinstance(results, list):
        return Outcome(failure=f"ruff did not report: {output_tail(completed)}")

    outcome = Outcome()

    for result in results:
        path = os.path.realpath(result.get("filename", ""))
        code = result.get("code")

        if code in RUFF_SYNTAX_ERRORS:
            outcome.unchecked.add(path)

        finding = finding_from(path, int(result.get("location", {}).get("row") or 0), RUFF_RULES.get(code or "", ""), "")
        outcome.findings += [finding] if finding and code in RUFF_RULES else []

    return outcome


def locate_phpstan(path: Path) -> Invocation | None:
    root = nearest(path, "vendor/bin/phpstan")

    return Invocation("phpstan", root, (str(root / "vendor" / "bin" / "phpstan"),), "project") if root else None


def phpstan_configuration(root: Path) -> Path:
    directory = cache_home() / "phpstan" / root_hash(root)
    directory.mkdir(parents=True, exist_ok=True)
    included = [f"    - {root / name}" for name in PHPSTAN_CONFIGURATIONS if (root / name).is_file()][:1]
    rules = [f"    - PersonalPHPStan\\Rules\\{rule.stem}" for rule in sorted((LINTERS_DIRECTORY / "phpstan" / "rules").glob("*.php"))]
    includes = ["includes:", *included, ""] if included else []
    level = [] if included else ["    level: 0"]
    parameters = ["parameters:", *level, f"    tmpDir: {directory / 'tmp'}", "    reportUnmatchedIgnoredErrors: false", ""]
    configuration = directory / "personal.neon"
    configuration.write_text("\n".join([*includes, *parameters, "rules:", *rules, ""]))

    return configuration


def phpstan_arguments(invocation: Invocation, files: list[str]) -> list[str]:
    configuration = str(phpstan_configuration(invocation.root))
    autoload = str(LINTERS_DIRECTORY / "phpstan" / "autoload.php")

    return ["analyse", "-c", configuration, "-a", autoload, "--error-format=json", "--no-progress", "--memory-limit=2G", *files]


def phpstan_finding(path: str, message: dict[str, object]) -> Finding | None:
    identifier = str(message.get("identifier", ""))
    rule = PHPSTAN_RULES.get(identifier, "passthrough")

    if identifier == PHPSTAN_ANALYSED:
        return None

    return finding_from(path, int(str(message.get("line") or 0)), rule, str(message.get("message", "")))


def phpstan_parse(completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    try:
        report = parsed_json(completed.stdout, '{"totals"')
    except ValueError:
        return Outcome(failure=f"phpstan did not report: {output_tail(completed)}")

    outcome = Outcome(checked=set())

    for reported_path, result in report.get("files", {}).items():
        path = os.path.realpath(reported_path)
        messages = result.get("messages", [])
        identifiers = {str(message.get("identifier", "")) for message in messages}
        outcome.unchecked |= {path} if PHPSTAN_PARSE_ERROR in identifiers else set()
        outcome.checked |= {path} if PHPSTAN_ANALYSED in identifiers else set()
        personal = [message for message in messages if str(message.get("identifier", "")).startswith(PHPSTAN_PERSONAL_PREFIX)]
        outcome.findings += [finding for finding in (phpstan_finding(path, message) for message in personal) if finding]

    for error in report.get("errors", []):
        named = {path for path in files if path in str(error) or os.path.relpath(path, invocation.root) in str(error)}

        if not named:
            return Outcome(failure=f"phpstan: {str(error)[:REPORTED_OUTPUT_LENGTH]}")

        outcome.unchecked |= named

    return outcome


def locate_clippy(path: Path) -> Invocation | None:
    manifest_directory = nearest(path, "Cargo.toml")
    cargo = shutil.which("cargo")

    if not manifest_directory or not cargo or not nearest(manifest_directory / "Cargo.toml", "Cargo.lock"):
        return None

    return Invocation("clippy", manifest_directory, (cargo, "clippy"), "project")


def clippy_arguments(invocation: Invocation, files: list[str]) -> list[str]:
    lints = [argument for code in CLIPPY_RULES for argument in ("-W", code)]

    return ["--locked", "--quiet", "--all-targets", "--message-format=json", "--", *lints]


def clippy_target(invocation: Invocation) -> Path:
    return cache_home() / "cargo" / root_hash(invocation.root)


def clippy_environment(invocation: Invocation) -> dict[str, str]:
    return {"CARGO_TARGET_DIR": str(clippy_target(invocation)), "CLIPPY_CONF_DIR": str(LINTERS_DIRECTORY / "clippy")}


def clippy_compiled_sources(invocation: Invocation) -> set[str]:
    sources = set()

    for dependency_file in clippy_target(invocation).rglob("*.d"):
        for row in dependency_file.read_text(errors="replace").splitlines():
            _target, _separator, dependencies = row.replace("\\ ", "\0").partition(": ")
            sources |= {clippy_path(invocation.root, dependency.replace("\0", " ")) for dependency in dependencies.split()}

    return sources


def clippy_path(root: Path, file_name: str) -> str:
    candidates = [root / file_name, *(directory / file_name for directory in ancestors(root / file_name))]

    return os.path.realpath(next((candidate for candidate in candidates if candidate.is_file()), root / file_name))


def clippy_finding(root: Path, message: dict[str, object]) -> Finding | None:
    rule = CLIPPY_RULES.get(str((message.get("code") or {}).get("code")), "")
    span = next((span for span in message.get("spans", []) if span.get("is_primary")), None)

    if not rule or not span:
        return None

    return finding_from(clippy_path(root, span["file_name"]), span["line_start"], rule, str(message.get("message", "")))


def clippy_parse(completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    outcome = Outcome(checked=clippy_compiled_sources(invocation) & files)
    is_built = False

    for row in completed.stdout.splitlines():
        try:
            event = json.loads(row)
        except ValueError:
            continue

        is_built = is_built or (event.get("reason") == "build-finished" and event.get("success") is True)
        finding = clippy_finding(invocation.root, event["message"]) if event.get("reason") == "compiler-message" else None
        outcome.findings += [finding] if finding else []

    return outcome if is_built else Outcome(failure=f"clippy did not build: {output_tail(completed)}")


LINTERS = (
    Linter("phpstan", (".php",), PHP_RULES, True, locate_phpstan, phpstan_arguments, phpstan_parse, excluded=(".blade.php",)),
    Linter(
        "eslint",
        (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue"),
        SCRIPT_RULES,
        False,
        locate_eslint,
        eslint_arguments,
        eslint_parse,
        provision=provision_eslint,
        is_provisioned=is_eslint_installed,
    ),
    Linter("ruff", (".py",), PYTHON_RULES, False, locate_ruff, ruff_arguments, ruff_parse),
    Linter("clippy", (".rs",), RUST_RULES, True, locate_clippy, clippy_arguments, clippy_parse, environment=clippy_environment),
)


def linter_for(path: str) -> Linter | None:
    return next((linter for linter in LINTERS if path.endswith(linter.extensions) and not path.endswith(linter.excluded)), None)


def planned_timeout(linter: Linter, invocation: Invocation, phase: str, timings: dict[str, float]) -> float | None:
    if phase != "edit":
        return PHASE_TIMEOUT_SECONDS.get(phase, PHASE_TIMEOUT_SECONDS[DEFAULT_PHASE])

    recorded = timings.get(invocation.key)
    is_pending_download = invocation.source == "pinned" and (recorded is None or not linter.is_provisioned())
    is_over_budget = recorded is not None and recorded > EDIT_BUDGET_SECONDS

    return None if linter.is_slow or is_pending_download or is_over_budget else EDIT_BUDGET_SECONDS


def run_invocation(linter: Linter, invocation: Invocation, files: list[str], phase: str, timings: dict[str, float]) -> Outcome:
    timeout = planned_timeout(linter, invocation, phase, timings)

    if timeout is None:
        return Outcome(is_deferred=True)

    if invocation.source == "pinned" and not linter.provision():
        return Outcome(failure=f"{linter.name} could not be installed")

    command = [*invocation.executable, *linter.arguments(invocation, [os.path.relpath(file, invocation.root) for file in files])]
    started_at = time.monotonic()

    try:
        completed = subprocess.run(
            command,
            cwd=invocation.root,
            env={**os.environ, **linter.environment(invocation)},
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired:
        record_timing(invocation, timeout)
        return Outcome(is_deferred=phase == "edit", failure="" if phase == "edit" else f"{linter.name} timed out after {timeout:.0f}s")
    except OSError as error:
        return Outcome(failure=f"{linter.name} did not start: {error}")

    record_timing(invocation, time.monotonic() - started_at)

    return linter.parse(completed, invocation, set(files))


def in_parallel(run: Callable[[int], Outcome], count: int) -> list[Outcome]:
    outcomes = [Outcome() for _index in range(count)]

    def run_into(index: int) -> None:
        try:
            outcomes[index] = run(index)
        except Exception as error:
            outcomes[index] = Outcome(failure=f"linter crashed: {error!r}")

    threads = [threading.Thread(target=run_into, args=(index,)) for index in range(count)]

    for thread in threads:
        thread.start()

    for thread in threads:
        thread.join()

    return outcomes


def grouped(paths: list[str], report: Report) -> dict[tuple[Linter, Invocation], dict[str, str]]:
    groups: dict[tuple[Linter, Invocation], dict[str, str]] = defaultdict(dict)

    for path in paths:
        real_path = os.path.realpath(path)
        linter = linter_for(path)

        if not linter or not os.path.isfile(real_path):
            continue

        invocation = linter.locate(Path(real_path))

        if invocation:
            groups[(linter, invocation)][real_path] = path
        else:
            report.failures.append(f"{linter.name} is not available for {path}")

    return groups


def nesting_kept(stack: list[tuple[int, bool]], finding: Finding, added: set[int]) -> bool:
    depth = int(finding.value("depth"))

    while stack and stack[-1][0] >= depth:
        stack.pop()

    is_flagged = finding.line in added and not any(flagged for _depth, flagged in stack)
    stack.append((depth, is_flagged))

    return is_flagged


def span_kept(finding: Finding, added: set[int]) -> bool:
    added_inside = sum(finding.line <= number <= finding.end for number in added)

    if finding.rule == "return-count":
        return added_inside > 0

    return added_inside > 0 and int(finding.value("length")) - added_inside <= MAXIMUM_FUNCTION_LINES


def selected(findings: list[Finding], added: set[int]) -> list[Finding]:
    nesting: list[tuple[int, bool]] = []
    kept: dict[tuple[int, str], Finding] = {}

    for finding in sorted(findings, key=lambda finding: finding.line):
        if finding.rule == "nesting":
            is_kept = nesting_kept(nesting, finding, added)
        elif finding.rule in SPAN_RULES:
            is_kept = span_kept(finding, added)
        else:
            is_kept = finding.line in added

        if is_kept:
            kept.setdefault((finding.line, finding.rule), finding)

    return list(kept.values())


def formatted(finding: Finding, path: str, lines: list[str]) -> str:
    location = f"{path}:{finding.line} {MESSAGES[finding.rule].format(**dict(finding.data))}"

    if finding.rule in WITHOUT_EXCERPT:
        return location

    excerpt = lines[finding.line - 1].strip()[:EXCERPT_LENGTH] if finding.line <= len(lines) else ""

    return f"{location}: {excerpt}"


def source_lines(path: str) -> list[str]:
    try:
        return Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []


def collect(report: Report, linter: Linter, outcome: Outcome, given: dict[str, str], numbers: dict[str, set[int]]) -> None:
    if outcome.failure:
        report.failures.append(outcome.failure)
        return

    for real_path, path in given.items():
        if outcome.has_checked(real_path):
            report.covered[path] = linter.rules
        else:
            report.failures.append(f"{linter.name} could not check {path}")

    by_path: dict[str, list[Finding]] = defaultdict(list)

    for finding in outcome.findings:
        if finding.path in given and given[finding.path] in report.covered:
            by_path[finding.path].append(finding)

    for real_path, findings in by_path.items():
        path = given[real_path]
        lines = source_lines(real_path)
        report.findings[path] += [formatted(finding, path, lines) for finding in selected(findings, numbers.get(path, set()))]


def lint(paths: list[str], numbers: dict[str, set[int]], phase: str = DEFAULT_PHASE) -> Report:
    report = Report()

    if os.environ.get(SWITCH_VARIABLE) == "off":
        return report

    groups = grouped(paths, report)
    keys = list(groups)
    timings = load_timings()
    outcomes = in_parallel(lambda index: run_invocation(*keys[index], list(groups[keys[index]]), phase, timings), len(keys))

    for key, outcome in zip(keys, outcomes, strict=True):
        collect(report, key[0], outcome, groups[key], numbers)

    return report


def current_phase() -> str:
    phase = os.environ.get(PHASE_VARIABLE, "")

    return phase if phase in PHASE_TIMEOUT_SECONDS else DEFAULT_PHASE


def main(paths: list[str]) -> int:
    report = lint(paths, added_line_numbers(), current_phase())
    findings = [finding for path in paths for finding in report.findings.get(path, [])]

    for failure in report.failures:
        print(failure, file=sys.stderr)

    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:MAXIMUM_REPORTED_FINDINGS]))
        return 1

    return LINTER_FAILED if report.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
