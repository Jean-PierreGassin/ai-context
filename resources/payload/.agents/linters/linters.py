from __future__ import annotations

import argparse
import fcntl
import functools
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

LINTERS_DIRECTORY = Path(__file__).resolve().parent
REGISTRY_DIRECTORY = LINTERS_DIRECTORY / "registry"
RULES_PATH = LINTERS_DIRECTORY / "rules.toml"
LANGUAGES_PATH = LINTERS_DIRECTORY / "languages.toml"
HOOKS_PATH = LINTERS_DIRECTORY / "hooks.toml"
FOREIGN_PATH = LINTERS_DIRECTORY / "foreign.toml"
FORMATS_PATH = LINTERS_DIRECTORY / "formats.toml"
SAMPLE_FILES = 20
SET_ATTRIBUTE_VALUES = {"set", "true"}
ATTRIBUTE_FIELDS = 3
NON_CODE = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\[^'\n]*|[^'\\\n])'""", re.DOTALL)
DOWNLOAD_CHUNK_BYTES = 1 << 20
SIGNAL_EXIT_BASE = 128
SWITCH_VARIABLE = "AGENTS_LINTERS"
PHASE_VARIABLE = "VERIFY_CHANGES_PHASE"
NOTICES_VARIABLE = "VERIFY_CHANGES_NOTICES"
REENTRY_VARIABLE = "AGENTS_LINTERS_ACTIVE"
DEFAULT_PHASE = "handoff"
EDIT_BUDGET_SECONDS = 2.0
TURN_BUDGET_SECONDS = 5.0
PHASE_TIMEOUT_SECONDS = {"edit": EDIT_BUDGET_SECONDS, "turn": TURN_BUDGET_SECONDS, "handoff": 400.0}
BUDGETED_PHASES = {"edit", "turn"}
PROVISION_TIMEOUT_SECONDS = 120.0
PROVISION_RETRY_SECONDS = 3600
LINTER_FAILED = 2
MAXIMUM_REPORTED_FINDINGS = 15
EXCERPT_LENGTH = 100
HASH_LENGTH = 16
TIMING_DECIMALS = 3
REPORTED_OUTPUT_LENGTH = 400
FILES_PLACEHOLDER = "{files}"
PASSTHROUGH = "passthrough"
VERSION_PATTERN = re.compile(r'"version"\s*:\s*"v?(\d+)')
SHEBANG = re.compile(r"^#!\s*(\S+)(?:\s+(?:-\S+\s+)*(\S+))?")


@dataclass(frozen=True)
class Rule:
    name: str
    message: str
    regex: tuple[str, ...]
    data: tuple[str, ...]
    patterns: dict[str, str]
    select: str
    limit: int
    has_excerpt: bool


@dataclass(frozen=True, eq=False)
class Entry:
    key: str
    language: str
    extensions: tuple[str, ...]
    shebangs: tuple[str, ...]
    excluded: tuple[str, ...]
    name: str
    is_slow: bool
    is_warmed: bool
    span: str
    format: str
    project: tuple[str, ...]
    version_file: str
    version_arguments: tuple[str, ...]
    minimum_version: int
    path: str
    root: tuple[str, ...]
    requires: tuple[str, ...]
    layer: str
    arguments: tuple[str, ...]
    environment: dict[str, str]
    pattern: str
    exit_codes: tuple[int, ...]
    passthrough: tuple[str, ...]
    listing: tuple[str, ...]
    provision: dict[str, Any]
    rules: dict[str, str]
    patterns: dict[str, str]

    @property
    def covered_rules(self) -> frozenset[str]:
        return frozenset(rule for rule in self.rules.values() if rule != PASSTHROUGH)

    def matches(self, path: str) -> bool:
        return path.endswith(self.extensions) and not path.endswith(self.excluded)

    def rule_for(self, linter_rule: str) -> str:
        if linter_rule in self.rules:
            return self.rules[linter_rule]

        return PASSTHROUGH if linter_rule.startswith(self.passthrough) and self.passthrough else ""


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
    notice: str = ""

    def has_checked(self, path: str) -> bool:
        return path not in self.unchecked and (self.checked is None or path in self.checked)


@dataclass(frozen=True)
class Invocation:
    linter: str
    root: Path
    executable: tuple[str, ...]
    source: str
    probe_seconds: float = field(default=0.0, compare=False)

    @property
    def key(self) -> str:
        return f"{self.linter} {self.source} {self.root}"


@dataclass
class Report:
    findings: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    covered: dict[str, frozenset[str]] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)

    def note(self, notice: str) -> None:
        if notice not in self.notices:
            self.notices.append(notice)

    def is_covered(self, path: str, finding: str) -> bool:
        rules = load_rules()
        location = re.match(re.escape(path) + r":\d+ ", finding)
        prefixes = tuple(prefix for rule in self.covered.get(path, frozenset()) for prefix in rules[rule].regex)

        return bool(location) and bool(prefixes) and finding[location.end() :].startswith(prefixes)


def cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agents" / "linters"


def state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "agents" / "linters"


def private_directory() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "agents" / "linters"


def root_hash(root: Path) -> str:
    return hashlib.sha256(str(root).encode()).hexdigest()[:HASH_LENGTH]


@functools.cache
def load_rules() -> dict[str, Rule]:
    rules = {}

    for name, settings in tomllib.loads(RULES_PATH.read_text()).items():
        rules[name] = Rule(
            name,
            settings["message"],
            tuple(settings.get("regex", ())),
            tuple(settings.get("data", ())),
            dict(settings.get("patterns", {})),
            settings.get("select", "line"),
            int(settings.get("limit", 0)),
            bool(settings.get("excerpt", True)),
        )

    return rules


def entry_from(key: str, settings: dict[str, Any]) -> Entry:
    linter = settings.get("linter", {})
    version = linter.get("version", {})

    return Entry(
        key=key,
        language=settings["language"],
        extensions=tuple(settings.get("extensions", ())),
        shebangs=tuple(settings.get("shebangs", ())),
        excluded=tuple(settings.get("excluded", ())),
        name=linter["name"],
        is_slow=bool(linter.get("slow", False)),
        is_warmed=bool(linter.get("warm", False)),
        span=linter.get("span", "length"),
        format=linter["format"],
        project=tuple(linter.get("project", ())),
        version_file=version.get("file", ""),
        version_arguments=tuple(version.get("arguments", ())),
        minimum_version=int(version.get("minimum", 0)),
        path=linter.get("path", ""),
        root=tuple(linter.get("root", ())),
        requires=tuple(linter.get("requires", ())),
        layer=linter.get("layer", ""),
        arguments=tuple(linter.get("arguments", (FILES_PLACEHOLDER,))),
        environment=dict(linter.get("environment", {})),
        pattern=linter.get("pattern", ""),
        exit_codes=tuple(linter.get("exit_codes", (0, 1))),
        passthrough=tuple(linter.get("passthrough", ())),
        listing=tuple(linter.get("listing", ())),
        provision=dict(settings.get("provision", {})),
        rules=dict(settings.get("rules", {})),
        patterns=dict(settings.get("patterns", {})),
    )


def registry_files() -> dict[str, Path]:
    files = {path.stem: path for path in sorted(REGISTRY_DIRECTORY.glob("*.toml"))}
    files.update({path.stem: path for path in sorted(private_directory().glob("*.toml"))})

    return files


def load_registry() -> list[Entry]:
    entries = []

    for key, path in registry_files().items():
        try:
            entries.append(entry_from(key, tomllib.loads(path.read_text())))
        except (OSError, ValueError, KeyError) as error:
            print(f"linter registry entry {path} is invalid: {error}", file=sys.stderr)

    return entries


def interpreter(path: str) -> str:
    try:
        with open(path, "rb") as source:
            first_line = source.readline(EXCERPT_LENGTH).decode(errors="replace")
    except OSError:
        return ""

    match = SHEBANG.match(first_line)

    if not match:
        return ""

    program = os.path.basename(match.group(1))

    return os.path.basename(match.group(2) or "") if program == "env" else program


@functools.cache
def load_languages() -> dict[str, dict[str, Any]]:
    return tomllib.loads(LANGUAGES_PATH.read_text())


def known_language(path: str) -> str:
    suffix = Path(path).suffix
    program = "" if suffix else interpreter(path)

    for settings in load_languages().values():
        is_extension = bool(suffix) and suffix in settings.get("extensions", ())
        is_shebang = bool(program) and program in settings.get("shebangs", ())

        if is_extension or is_shebang:
            return settings["language"]

    return ""


def entry_for(path: str, entries: list[Entry]) -> Entry | None:
    by_extension = next((entry for entry in entries if entry.matches(path)), None)

    if by_extension or Path(path).suffix:
        return by_extension

    program = interpreter(path)

    return next((entry for entry in entries if program and program in entry.shebangs), None)


def ancestors(path: Path) -> Iterator[Path]:
    for directory in path.parents:
        yield directory

        if (directory / ".git").exists():
            return


def nearest(path: Path, marker: str) -> Path | None:
    return next((directory for directory in ancestors(path) if (directory / marker).exists()), None)


def project_root(path: Path) -> Path:
    return nearest(path, ".git") or path.parent


@functools.cache
def load_foreign() -> dict[str, Any]:
    return tomllib.loads(FOREIGN_PATH.read_text())


def has_marker(path: Path) -> bool:
    settings = load_foreign()

    try:
        with path.open(errors="replace") as source:
            head = [source.readline() for _ in range(settings["marker_lines"])]
    except OSError:
        return False

    return any(marker in line for line in head for marker in settings["markers"])


def is_foreign_path(path: Path, root: Path) -> bool:
    settings = load_foreign()
    relative = path.relative_to(root) if path.is_relative_to(root) else Path(path.name)
    in_folder = any(part in settings["folders"] for part in relative.parts[:-1])
    is_lockfile = any(path.match(pattern) for pattern in settings["files"])

    return in_folder or is_lockfile or has_marker(path)


def attributed_paths(root: Path, paths: list[Path]) -> set[Path]:
    relative = [str(path.relative_to(root)) for path in paths if path.is_relative_to(root)]

    if not relative or not (root / ".git").exists():
        return set()

    try:
        completed = subprocess.run(["git", "-C", str(root), "check-attr", "-z", *load_foreign()["attributes"], "--", *relative], capture_output=True, text=True, check=False)
    except OSError:
        return set()

    fields = completed.stdout.split("\0")
    records = zip(*(fields[offset::ATTRIBUTE_FIELDS] for offset in range(ATTRIBUTE_FIELDS)), strict=False)

    return {root / name for name, _, value in records if value in SET_ATTRIBUTE_VALUES}


def owned_paths(paths: list[str]) -> list[str]:
    real = {path: Path(os.path.realpath(path)) for path in paths}
    by_root: dict[Path, list[Path]] = defaultdict(list)

    for path in real.values():
        by_root[project_root(path)].append(path)

    foreign = {path for root, members in by_root.items() for path in members if is_foreign_path(path, root)}
    foreign |= {path for root, members in by_root.items() for path in attributed_paths(root, members)}

    return [path for path in paths if real[path] not in foreign]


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


def parsed_json(text: str, opening: str) -> Any:
    start = text.find(opening)

    if start == -1:
        raise ValueError("no JSON report")

    return json.JSONDecoder().raw_decode(text[start:])[0]


def output_tail(completed: subprocess.CompletedProcess[str]) -> str:
    return (completed.stderr or completed.stdout).strip()[-REPORTED_OUTPUT_LENGTH:]


def message_value(pattern: str, text: str) -> str:
    match = re.search(pattern, text) if pattern else None

    return next((group for group in match.groups() if group), "") if match else ""


def finding_from(entry: Entry, path: str, line: int, linter_rule: str, text: str) -> Finding | None:
    rule_name = entry.rule_for(linter_rule)
    rule = load_rules().get(rule_name)

    if not rule or not line:
        return None

    patterns = {**rule.patterns, **entry.patterns}
    data = tuple((name, message_value(patterns.get(name, ""), text)) for name in rule.data)

    if not all(value for _name, value in data):
        return None

    length = dict(data).get("length", "")
    end = line + int(length) - 1 if length.isdigit() else line

    return Finding(path, line, rule_name, data, end)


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


@dataclass(frozen=True)
class Timing:
    seconds: float
    timed_out: bool

    def is_over(self, budget: float) -> bool:
        return self.seconds > budget or (self.timed_out and self.seconds >= budget)


def load_timings() -> dict[str, Timing]:
    try:
        recorded = json.loads(timings_path().read_text())
    except (OSError, ValueError):
        return {}

    return {key: Timing(float(value["seconds"]), bool(value["timed_out"])) for key, value in recorded.items() if isinstance(value, dict)}


def record_timing(invocation: Invocation, seconds: float, timed_out: bool = False) -> None:
    with locked(cache_home() / ".timings.lock"):
        timings = {key: {"seconds": timing.seconds, "timed_out": timing.timed_out} for key, timing in load_timings().items()}
        timings[invocation.key] = {"seconds": round(seconds, TIMING_DECIMALS), "timed_out": timed_out}
        timings_path().write_text(json.dumps(timings, indent=2, sort_keys=True) + "\n")


def major_version(path: Path) -> int:
    try:
        match = VERSION_PATTERN.search(path.read_text(errors="replace"))
    except OSError:
        return 0

    return int(match.group(1)) if match else 0


def project_copy(entry: Entry, path: Path) -> Invocation | None:
    for directory in ancestors(path):
        for relative in entry.project:
            binary = directory / relative
            is_recent = not entry.version_file or major_version(directory / entry.version_file) >= entry.minimum_version

            if binary.exists() and is_recent:
                return Invocation(entry.name, directory, (str(binary),), "project")

    return None


def invocation_root(entry: Entry, path: Path) -> Path | None:
    root = next((found for found in (nearest(path, marker) for marker in entry.root) if found), None)

    if entry.root and entry.requires and not root:
        return None

    root = root or project_root(path)
    is_complete = all(any((directory / required).exists() for directory in (root, *ancestors(root))) for required in entry.requires)

    return root if is_complete else None


def pinned_directory(entry: Entry) -> Path:
    return cache_home() / "tools" / entry.name


def pinned_executable(entry: Entry) -> Path:
    return pinned_directory(entry) / entry.provision.get("executable", "")


def pinned_files(entry: Entry) -> list[Path]:
    return [LINTERS_DIRECTORY / name for name in entry.provision.get("files", [])]


def pinned_stamp(entry: Entry) -> str:
    sources = [path.read_text() for path in pinned_files(entry) if path.is_file()]

    return "\0".join([*sources, entry.provision.get("url", ""), entry.provision.get("sha256", "")])


def is_provisioned(entry: Entry) -> bool:
    stamp = pinned_directory(entry) / ".pinned"

    return pinned_executable(entry).is_file() and stamp.is_file() and stamp.read_text() == pinned_stamp(entry)


def downloaded(entry: Entry, directory: Path) -> bool:
    url = entry.provision.get("url", "")
    digest = hashlib.sha256()
    deadline = time.monotonic() + PROVISION_TIMEOUT_SECONDS
    target = directory / entry.provision.get("executable", "")
    partial = target.with_name(target.name + ".part")

    if not url.startswith(("https://", "file://")) or not re.fullmatch(r"[0-9a-f]{64}", entry.provision.get("sha256", "")):
        return False

    target.parent.mkdir(parents=True, exist_ok=True)

    with urllib.request.urlopen(url, timeout=PROVISION_TIMEOUT_SECONDS) as response, partial.open("wb") as written:
        while chunk := response.read(DOWNLOAD_CHUNK_BYTES):
            if time.monotonic() > deadline:
                return False

            digest.update(chunk)
            written.write(chunk)

    if digest.hexdigest() != entry.provision["sha256"]:
        partial.unlink()
        return False

    partial.replace(target)

    return True


def npm_command(_entry: Entry, _directory: Path) -> list[str] | None:
    npm = shutil.which("npm")

    return [npm, "ci", "--no-audit", "--no-fund", "--ignore-scripts", "--omit=dev", "--loglevel=error"] if npm else None


def pip_command(entry: Entry, directory: Path) -> list[str] | None:
    requirements = [option for path in pinned_files(entry) for option in ("-r", path.name)]
    locked_options = ["--require-hashes", "--only-binary", ":all:", *requirements]
    uv = shutil.which("uv")
    python = shutil.which("python3")

    if uv:
        return [uv, "pip", "install", "--quiet", "--target", str(directory), *locked_options]

    pip = [python, "-m", "pip", "install", "--quiet", "--no-cache-dir", "--disable-pip-version-check", "--target", str(directory), *locked_options]

    return pip if python else None


def commanded(entry: Entry, directory: Path, installer: Installer) -> bool:
    files = pinned_files(entry)
    command = installer.command(entry, directory) if installer.command else None
    environment = {name: value.format(cache=cache_home()) for name, value in installer.environment.items()}

    if not command or not files or not all(path.is_file() for path in files):
        return False

    for path in files:
        shutil.copyfile(path, directory / path.name)

    completed = run_grouped(command, PROVISION_TIMEOUT_SECONDS, cwd=directory, env={**os.environ, **environment})

    return completed.returncode == 0


@dataclass(frozen=True)
class Installer:
    programs: tuple[str, ...]
    command: Callable[[Entry, Path], list[str] | None] | None
    environment: dict[str, str]


INSTALLERS = {
    "npm": Installer(("npm",), npm_command, {"npm_config_cache": "{cache}/npm", "npm_config_update_notifier": "false"}),
    "pip": Installer(("uv", "python3"), pip_command, {"UV_CACHE_DIR": "{cache}/uv", "UV_PYTHON_DOWNLOADS": "never"}),
    "download": Installer((), None, {}),
}


def installer_for(entry: Entry) -> Installer | None:
    installer = INSTALLERS.get(entry.provision.get("installer", ""))
    needs = entry.provision.get("needs", ())

    if not installer or not all(shutil.which(program) for program in needs):
        return None

    return installer if not installer.programs or any(shutil.which(program) for program in installer.programs) else None


def install(entry: Entry, installer: Installer) -> bool:
    directory = pinned_directory(entry)
    fresh = directory.with_name(f".{entry.name}.new")
    retired = directory.with_name(f".{entry.name}.old")

    for leftover in (fresh, retired):
        shutil.rmtree(leftover, ignore_errors=True)

    fresh.mkdir(parents=True)

    try:
        is_installed = commanded(entry, fresh, installer) if installer.command else downloaded(entry, fresh)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        is_installed = False

    if not is_installed or not (fresh / entry.provision.get("executable", "")).is_file():
        shutil.rmtree(fresh, ignore_errors=True)
        return False

    (fresh / ".pinned").write_text(pinned_stamp(entry))

    if directory.exists():
        directory.replace(retired)

    fresh.replace(directory)
    shutil.rmtree(retired, ignore_errors=True)

    return True


def provision(entry: Entry) -> bool:
    installer = installer_for(entry)
    directory = pinned_directory(entry)
    failed_marker = directory.with_name(f".{entry.name}.failed")

    with locked(directory.with_name(f".{entry.name}.lock")):
        if is_provisioned(entry):
            return True

        if not installer or (failed_marker.exists() and time.time() - failed_marker.stat().st_mtime < PROVISION_RETRY_SECONDS):
            return False

        is_installed = install(entry, installer)
        failed_marker.unlink(missing_ok=True)

        if not is_installed:
            failed_marker.touch()

        return is_installed


def version_on_path(binary: str, arguments: tuple[str, ...]) -> int:
    real_path = os.path.realpath(binary)
    key = f"{real_path} {os.stat(real_path).st_mtime_ns}"
    versions_path = cache_home() / "versions.json"

    with locked(cache_home() / ".versions.lock"):
        try:
            versions = json.loads(versions_path.read_text())
        except (OSError, ValueError):
            versions = {}

        if key not in versions:
            try:
                completed = run_grouped([binary, *arguments], EDIT_BUDGET_SECONDS)
                match = re.search(r"(\d+)\.", completed.stdout)
            except (OSError, subprocess.TimeoutExpired):
                match = None

            versions[key] = int(match.group(1)) if match else 0
            versions_path.write_text(json.dumps(versions, indent=2, sort_keys=True) + "\n")

    return versions[key]


def path_copy(entry: Entry, root: Path) -> Invocation | None:
    binary = shutil.which(entry.path) if entry.path else None

    if not binary:
        return None

    started_at = time.monotonic()

    if entry.version_arguments and version_on_path(binary, entry.version_arguments) < entry.minimum_version:
        return None

    return Invocation(entry.name, root, (binary,), "path", time.monotonic() - started_at)


def pinned_copy(entry: Entry, root: Path) -> Invocation | None:
    if not installer_for(entry) and not is_provisioned(entry):
        return None

    runner = shutil.which(entry.provision["runner"]) if entry.provision.get("runner") else None
    executable = (runner, str(pinned_executable(entry))) if runner else (str(pinned_executable(entry)),)
    is_runnable = runner or not entry.provision.get("runner")

    return Invocation(entry.name, root, executable, "pinned") if is_runnable else None


def locate(entry: Entry, path: Path) -> Invocation | None:
    root = invocation_root(entry, path)

    if not root:
        return None

    return project_copy(entry, path) or path_copy(entry, root) or (pinned_copy(entry, root) if entry.provision else None)


def placeholders(entry: Entry, invocation: Invocation) -> dict[str, str]:
    values = {
        "personal": str(LINTERS_DIRECTORY),
        "private": str(private_directory()),
        "cache": str(cache_home()),
        "root": str(invocation.root),
        "root_hash": root_hash(invocation.root),
    }

    if entry.layer:
        values["layer"] = str(layered(entry, invocation))

    return values


def environment_for(entry: Entry, invocation: Invocation) -> dict[str, str]:
    values = placeholders(entry, invocation)

    return {name: value.format(**values) for name, value in entry.environment.items()}


def layer_directory(linter: str, invocation: Invocation) -> Path:
    directory = cache_home() / linter / root_hash(invocation.root)
    directory.mkdir(parents=True, exist_ok=True)

    return directory


PHPSTAN_CONFIGURATIONS = ("phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon")


PHP_NAMESPACE = re.compile(r"^namespace\s+([\w\\]+)\s*;", re.MULTILINE)


def php_class(path: Path) -> str:
    match = PHP_NAMESPACE.search(path.read_text(errors="replace"))

    return f"{match.group(1)}\\{path.stem}" if match else path.stem


def phpstan_neon(entry: Entry, invocation: Invocation) -> Path:
    root = invocation.root
    directory = layer_directory("phpstan", invocation)
    rule_files = [*sorted((LINTERS_DIRECTORY / "phpstan" / "rules").glob("*.php")), *sorted((private_directory() / "phpstan" / "rules").glob("*.php"))]
    included = [f"    - {root / name}" for name in PHPSTAN_CONFIGURATIONS if (root / name).is_file()][:1]
    rules = [f"    - {php_class(rule)}" for rule in rule_files]
    includes = ["includes:", *included, ""] if included else []
    level = [] if included else ["    level: 0"]
    parameters = ["parameters:", *level, f"    tmpDir: {directory / 'tmp'}", "    reportUnmatchedIgnoredErrors: false", ""]
    configuration = directory / "personal.neon"
    configuration.write_text("\n".join([*includes, *parameters, "rules:", *rules, ""]))

    return configuration


ESLINT_CONFIGURATIONS = tuple(f"eslint.config.{extension}" for extension in ("js", "mjs", "cjs", "ts", "mts", "cts"))
TYPESCRIPT_SUFFIXES = (".ts", ".mts", ".cts")


def eslint_flat(entry: Entry, invocation: Invocation) -> Path:
    personal = LINTERS_DIRECTORY / "eslint" / "eslint.config.mjs"
    projects = [path for path in (invocation.root / name for name in ESLINT_CONFIGURATIONS) if path.is_file()][:1]
    extras = [path for path in [private_directory() / "eslint" / "eslint.config.mjs"] if path.is_file()]

    if not projects and not extras:
        return personal

    suffix = ".mts" if any(path.suffix in TYPESCRIPT_SUFFIXES for path in projects) else ".mjs"
    configuration = layer_directory("eslint", invocation) / f"eslint.config{suffix}"
    project_locations = json.dumps([path.as_uri() for path in projects])
    extra_locations = json.dumps([path.as_uri() for path in extras])
    configuration.write_text(f"import {{ layered }} from {json.dumps(personal.as_uri())};\n\nexport default await layered({project_locations}, {extra_locations});\n")

    return configuration


CLIPPY_CONFIGURATIONS = ("clippy.toml", ".clippy.toml")
BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def toml_key(key: str) -> str:
    return key if BARE_KEY.match(key) else json.dumps(key)


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"

    if isinstance(value, list):
        return "[" + ", ".join(toml_value(item) for item in value) + "]"

    if isinstance(value, dict):
        return "{ " + ", ".join(f"{toml_key(key)} = {toml_value(item)}" for key, item in value.items()) + " }"

    return str(value) if isinstance(value, (int, float)) else json.dumps(str(value))


def clippy_toml(entry: Entry, invocation: Invocation) -> Path:
    personal = LINTERS_DIRECTORY / "clippy"
    manifest = invocation.root / "Cargo.toml"
    found = [directory / name for name in CLIPPY_CONFIGURATIONS for directory in [nearest(manifest, name)] if directory]

    if not found:
        return personal

    settings = {**tomllib.loads(found[0].read_text()), **tomllib.loads((personal / "clippy.toml").read_text())}
    directory = layer_directory("clippy", invocation)
    (directory / "clippy.toml").write_text("".join(f"{toml_key(key)} = {toml_value(value)}\n" for key, value in settings.items()))

    return directory


LAYERS: dict[str, Callable[[Entry, Invocation], Path]] = {"phpstan-neon": phpstan_neon, "eslint-flat": eslint_flat, "clippy-toml": clippy_toml}
LAYER_ANCHORS = {"eslint-flat": ESLINT_CONFIGURATIONS}


def anchored(entry: Entry, invocation: Invocation, path: Path) -> Invocation:
    names = LAYER_ANCHORS.get(entry.layer, ())
    directory = next((directory for directory in ancestors(path) if any((directory / name).is_file() for name in names)), None)

    return replace(invocation, root=directory) if directory else invocation


@functools.cache
def layered(entry: Entry, invocation: Invocation) -> Path:
    return LAYERS[entry.layer](entry, invocation)


def expanded(arguments: tuple[str, ...], values: dict[str, str], files: list[str]) -> list[str]:
    result = []

    for argument in arguments:
        result += files if argument == FILES_PLACEHOLDER else [argument.format(**values)]

    return result


def arguments_for(entry: Entry, invocation: Invocation, files: list[str]) -> list[str]:
    return expanded(entry.arguments, placeholders(entry, invocation), files)


def resolved(invocation: Invocation, reported_path: str) -> str:
    return os.path.realpath(invocation.root / reported_path)


def collected(findings: list[Finding | None]) -> list[Finding]:
    return [finding for finding in findings if finding]


def eslint_json(entry: Entry, completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    try:
        results = parsed_json(completed.stdout, "[") if completed.returncode in entry.exit_codes else None
    except ValueError:
        results = None

    if not isinstance(results, list):
        return Outcome(failure=f"{entry.name} did not report: {output_tail(completed)}")

    outcome = Outcome(checked={resolved(invocation, result.get("filePath", "")) for result in results})

    for result in results:
        path = resolved(invocation, result.get("filePath", ""))
        messages = result.get("messages", [])
        outcome.unchecked |= {path} if any(message.get("fatal") for message in messages) else set()
        found = [finding_from(entry, path, int(message.get("line") or 0), message.get("ruleId") or "", str(message.get("message", ""))) for message in messages]
        outcome.findings += collected(found)

    return outcome


RUFF_SYNTAX_ERRORS = {None, "invalid-syntax", "E999"}


def ruff_json(entry: Entry, completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    try:
        results = parsed_json(completed.stdout, "[") if completed.returncode in entry.exit_codes else None
    except ValueError:
        results = None

    if not isinstance(results, list):
        return Outcome(failure=f"{entry.name} did not report: {output_tail(completed)}")

    outcome = Outcome()

    for result in results:
        path = resolved(invocation, result.get("filename", ""))
        code = result.get("code")
        outcome.unchecked |= {path} if code in RUFF_SYNTAX_ERRORS else set()
        row = int(result.get("location", {}).get("row") or 0)
        outcome.findings += collected([finding_from(entry, path, row, code or "", str(result.get("message", "")))])

    return outcome


PHPSTAN_PARSE_ERROR = "phpstan.parse"
PHPSTAN_ANALYSED = "personal.analysed"


def phpstan_json(entry: Entry, completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    try:
        report = parsed_json(completed.stdout, '{"totals"')
    except ValueError:
        return Outcome(failure=f"{entry.name} did not report: {output_tail(completed)}")

    outcome = Outcome(checked=set())

    for reported_path, result in report.get("files", {}).items():
        path = resolved(invocation, reported_path)
        messages = [message for message in result.get("messages", []) if message.get("identifier") != PHPSTAN_ANALYSED]
        identifiers = {str(message.get("identifier", "")) for message in result.get("messages", [])}
        outcome.unchecked |= {path} if PHPSTAN_PARSE_ERROR in identifiers else set()
        outcome.checked |= {path} if PHPSTAN_ANALYSED in identifiers else set()
        found = [finding_from(entry, path, int(str(message.get("line") or 0)), str(message.get("identifier", "")), str(message.get("message", ""))) for message in messages]
        outcome.findings += collected(found)

    for error in report.get("errors", []):
        named = {path for path in files if path in str(error) or os.path.relpath(path, invocation.root) in str(error)}

        if not named:
            return Outcome(failure=f"{entry.name}: {str(error)[:REPORTED_OUTPUT_LENGTH]}")

        outcome.unchecked |= named

    return outcome


def cargo_path(root: Path, file_name: str) -> str:
    candidates = [root / file_name, *(directory / file_name for directory in ancestors(root / file_name))]

    return os.path.realpath(next((candidate for candidate in candidates if candidate.is_file()), root / file_name))


def cargo_compiled_sources(target: Path, root: Path) -> set[str]:
    sources = set()

    for dependency_file in target.rglob("*.d"):
        for row in dependency_file.read_text(errors="replace").splitlines():
            _target, _separator, dependencies = row.replace("\\ ", "\0").partition(": ")
            sources |= {cargo_path(root, dependency.replace("\0", " ")) for dependency in dependencies.split()}

    return sources


def cargo_finding(entry: Entry, root: Path, message: dict[str, Any]) -> Finding | None:
    code = str((message.get("code") or {}).get("code"))
    span = next((span for span in message.get("spans", []) if span.get("is_primary")), None)

    if not span:
        return None

    return finding_from(entry, cargo_path(root, span["file_name"]), span["line_start"], code, str(message.get("message", "")))


def cargo_json(entry: Entry, completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    target = Path(environment_for(entry, invocation).get("CARGO_TARGET_DIR", str(invocation.root / "target")))
    outcome = Outcome(checked=cargo_compiled_sources(target, invocation.root) & files)
    is_built = False

    for row in completed.stdout.splitlines():
        try:
            event = json.loads(row)
        except ValueError:
            continue

        is_built = is_built or (event.get("reason") == "build-finished" and event.get("success") is True)
        finding = cargo_finding(entry, invocation.root, event["message"]) if event.get("reason") == "compiler-message" else None
        outcome.findings += collected([finding])

    return outcome if is_built else Outcome(failure=f"{entry.name} did not build: {output_tail(completed)}")


def pattern_lines(entry: Entry, completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    if completed.returncode not in entry.exit_codes:
        return Outcome(failure=f"{entry.name} failed: {output_tail(completed)}")

    outcome = Outcome()
    pattern = re.compile(entry.pattern)

    for row in completed.stdout.splitlines():
        match = pattern.match(row)

        if match:
            path = resolved(invocation, match.group("path"))
            outcome.findings += collected([finding_from(entry, path, int(match.group("line")), match.group("rule"), match.group("message"))])

    return outcome


def sarif_location(result: dict[str, Any]) -> tuple[str, int]:
    physical = (result.get("locations") or [{}])[0].get("physicalLocation", {})
    uri = str(physical.get("artifactLocation", {}).get("uri", "")).removeprefix("file://")

    return uri, int(physical.get("region", {}).get("startLine") or 0)


def sarif(entry: Entry, completed: subprocess.CompletedProcess[str], invocation: Invocation, files: set[str]) -> Outcome:
    try:
        report = parsed_json(completed.stdout, "{") if completed.returncode in entry.exit_codes else None
    except ValueError:
        report = None

    if not isinstance(report, dict):
        return Outcome(failure=f"{entry.name} did not report: {output_tail(completed)}")

    outcome = Outcome()

    for result in (result for run in report.get("runs", []) for result in run.get("results", [])):
        uri, line = sarif_location(result)
        text = str(result.get("message", {}).get("text", ""))
        outcome.findings += collected([finding_from(entry, resolved(invocation, uri), line, str(result.get("ruleId", "")), text)])

    return outcome


Parser = Callable[[Entry, subprocess.CompletedProcess[str], Invocation, set[str]], Outcome]
FORMATS: dict[str, Parser] = {
    "eslint-json": eslint_json,
    "ruff-json": ruff_json,
    "phpstan-json": phpstan_json,
    "cargo-json": cargo_json,
    "pattern": pattern_lines,
    "sarif": sarif,
}


def planned_timeout(entry: Entry, invocation: Invocation, phase: str, timings: dict[str, Timing]) -> float | None:
    budget = PHASE_TIMEOUT_SECONDS.get(phase, PHASE_TIMEOUT_SECONDS[DEFAULT_PHASE])

    if phase not in BUDGETED_PHASES:
        return budget

    recorded = timings.get(invocation.key)
    is_kept_off = phase == "edit" and (entry.is_slow or (invocation.source == "pinned" and recorded is None))
    is_over_budget = recorded is not None and recorded.is_over(budget)

    return None if is_kept_off or is_over_budget else budget


def deferred(entry: Entry, phase: str, notice: str = "") -> Outcome:
    budget_notice = f"{entry.name} is over the {PHASE_TIMEOUT_SECONDS[phase]:.0f} s turn budget; its rules wait for the handoff check." if phase == "turn" else ""

    return Outcome(notice=notice or budget_notice)


def run_invocation(entry: Entry, invocation: Invocation, files: list[str], phase: str, timings: dict[str, Timing]) -> Outcome:
    budget = planned_timeout(entry, invocation, phase, timings)

    if budget is None:
        return deferred(entry, phase)

    if invocation.source == "pinned" and phase in BUDGETED_PHASES and not is_provisioned(entry):
        return deferred(entry, phase, f"{entry.name} is not installed yet; it installs at the handoff check, and its rules wait for it." if phase == "turn" else "")

    if invocation.source == "pinned" and not provision(entry):
        return Outcome(failure=f"{entry.name} could not be installed", notice=f"{entry.name} could not be installed for {entry.language}; regex rules only.")

    relative_files = [os.path.relpath(file, invocation.root) for file in files]
    started_at = time.monotonic()
    deadline = started_at + budget - invocation.probe_seconds

    try:
        completed = executed(entry, invocation, arguments_for(entry, invocation, relative_files), deadline - time.monotonic())
        listing = executed(entry, invocation, expanded(entry.listing, placeholders(entry, invocation), relative_files), deadline - time.monotonic()) if entry.listing else None
    except subprocess.TimeoutExpired:
        record_timing(invocation, budget, timed_out=True)
        return deferred(entry, phase) if phase in BUDGETED_PHASES else Outcome(failure=f"{entry.name} timed out after {budget:.0f}s")
    except OSError as error:
        return Outcome(failure=f"{entry.name} did not start: {error}")

    record_timing(invocation, time.monotonic() - started_at + invocation.probe_seconds)
    outcome = FORMATS[entry.format](entry, completed, invocation, set(files))

    if listing and listing.returncode in entry.exit_codes:
        listed = {resolved(invocation, row.strip()) for row in listing.stdout.splitlines() if row.strip()}
        outcome.checked = (set(files) if outcome.checked is None else outcome.checked) & listed

    return outcome


LIVE_GROUPS: set[int] = set()
LIVE_GROUPS_LOCK = threading.RLock()


def kill_group(group: int) -> None:
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(group, signal.SIGKILL)


def stopped(signal_number: int, _frame: object) -> None:
    with LIVE_GROUPS_LOCK:
        for group in list(LIVE_GROUPS):
            kill_group(group)

    os._exit(SIGNAL_EXIT_BASE + signal_number)


def stop_groups_on_signal() -> None:
    if threading.current_thread() is threading.main_thread():
        for signal_number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signal_number, stopped)


def run_grouped(command: list[str], timeout: float, **options: Any) -> subprocess.CompletedProcess[str]:
    if timeout <= 0:
        raise subprocess.TimeoutExpired(command, timeout)

    with LIVE_GROUPS_LOCK:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True, **options)
        LIVE_GROUPS.add(process.pid)

    try:
        with process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_group(process.pid)
                process.communicate()
                raise
    finally:
        with LIVE_GROUPS_LOCK:
            LIVE_GROUPS.discard(process.pid)

    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def executed(entry: Entry, invocation: Invocation, arguments: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    environment = {**os.environ, **environment_for(entry, invocation), REENTRY_VARIABLE: "1"}

    return run_grouped([*invocation.executable, *arguments], timeout, cwd=invocation.root, env=environment)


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


def grouped(paths: list[str], report: Report) -> dict[tuple[Entry, Invocation], dict[str, str]]:
    entries = load_registry()
    groups: dict[tuple[Entry, Invocation], dict[str, str]] = defaultdict(dict)

    for path in paths:
        real_path = os.path.realpath(path)

        if not os.path.isfile(real_path):
            continue

        entry = entry_for(path, entries)
        language = "" if entry else known_language(path)

        if language:
            report.note(f"No linter for {language}; regex rules only. Add one with ai-context linters add {language.lower()} -- <linter command>.")

        if not entry:
            continue

        invocation = locate(entry, Path(real_path))

        if invocation:
            groups[(entry, anchored(entry, invocation, Path(real_path)))][real_path] = path
        else:
            report.failures.append(f"{entry.name} is not available for {path}")
            report.note(f"{entry.name} is not available for {entry.language}; regex rules only.")

    return groups


def nesting_kept(stack: list[tuple[int, bool]], finding: Finding, added: set[int]) -> bool:
    depth = int(finding.value("depth"))

    while stack and stack[-1][0] >= depth:
        stack.pop()

    is_flagged = finding.line in added and not any(flagged for _depth, flagged in stack)
    stack.append((depth, is_flagged))

    return is_flagged


def span_kept(finding: Finding, rule: Rule, counted: set[int]) -> bool:
    added_inside = sum(finding.line <= number <= finding.end for number in counted)

    if rule.select == "touched":
        return added_inside > 0

    return added_inside > 0 and int(finding.value("length")) - added_inside <= rule.limit


def selected(findings: list[Finding], added: set[int], counted: set[int]) -> list[Finding]:
    rules = load_rules()
    nesting: list[tuple[int, bool]] = []
    kept: dict[tuple[int, str], Finding] = {}

    for finding in sorted(findings, key=lambda finding: finding.line):
        rule = rules[finding.rule]

        if rule.select == "outermost":
            is_kept = nesting_kept(nesting, finding, added)
        elif rule.select in ("grown", "touched"):
            is_kept = span_kept(finding, rule, counted)
        else:
            is_kept = finding.line in added

        if is_kept:
            kept.setdefault((finding.line, finding.rule), finding)

    return list(kept.values())


def formatted(finding: Finding, path: str, lines: list[str]) -> str:
    rule = load_rules()[finding.rule]
    location = f"{path}:{finding.line} {rule.message.format(**dict(finding.data))}"

    if not rule.has_excerpt:
        return location

    excerpt = lines[finding.line - 1].strip()[:EXCERPT_LENGTH] if finding.line <= len(lines) else ""

    return f"{location}: {excerpt}"


def source_lines(path: str) -> list[str]:
    try:
        return Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []


def collect(report: Report, entry: Entry, outcome: Outcome, given: dict[str, str], numbers: dict[str, set[int]]) -> None:
    if outcome.notice:
        report.note(outcome.notice)

    if outcome.failure:
        report.failures.append(outcome.failure)
        return

    for real_path, path in given.items():
        if outcome.has_checked(real_path):
            report.covered[path] = entry.covered_rules
        else:
            report.failures.append(f"{entry.name} could not check {path}")

    by_path: dict[str, list[Finding]] = defaultdict(list)

    for finding in outcome.findings:
        if finding.path in given and given[finding.path] in report.covered:
            by_path[finding.path].append(finding)

    for real_path, findings in by_path.items():
        path = given[real_path]
        lines = source_lines(real_path)
        added = numbers.get(path, set())

        if entry.span != "source":
            report.findings[path] += [formatted(finding, path, lines) for finding in selected(findings, added, added)]
            continue

        code = code_lines(lines)
        spanned = [replace(finding, end=source_end(code, finding.line)) if finding.end > finding.line else finding for finding in findings]
        added_code = {number for number in added if 0 < number <= len(code) and code[number - 1].strip()}
        report.findings[path] += [formatted(finding, path, lines) for finding in selected(spanned, added, added_code)]


def code_lines(lines: list[str]) -> list[str]:
    def blanked(match: re.Match[str]) -> str:
        text = match.group()
        kept = '""' if text.startswith('"') else "''" if text.startswith("'") else ""

        return kept + "\n" * text.count("\n")

    return NON_CODE.sub(blanked, "\n".join(lines)).split("\n")


def brace_end(lines: list[str], start: int) -> int | None:
    depth = 0
    is_open = False

    for number in range(start, len(lines) + 1):
        for character in lines[number - 1]:
            depth += (character == "{") - (character == "}")
            is_open = is_open or character == "{"

            if is_open and depth == 0:
                return number

    return None


def indented_end(lines: list[str], start: int) -> int:
    indent = len(lines[start - 1]) - len(lines[start - 1].lstrip())
    end = start

    for number in range(start + 1, len(lines) + 1):
        text = lines[number - 1]

        if text.strip() and len(text) - len(text.lstrip()) <= indent:
            break

        end = number if text.strip() else end

    return end


def source_end(lines: list[str], start: int) -> int:
    if not 0 < start <= len(lines):
        return start

    return brace_end(lines, start) or indented_end(lines, start)


def lint(paths: list[str], numbers: dict[str, set[int]], phase: str = DEFAULT_PHASE) -> Report:
    report = Report()

    if os.environ.get(SWITCH_VARIABLE) == "off":
        return report

    stop_groups_on_signal()
    groups = grouped(paths, report)
    keys = list(groups)
    timings = load_timings()
    outcomes = in_parallel(lambda index: run_invocation(*keys[index], list(groups[keys[index]]), phase, timings), len(keys))

    for key, outcome in zip(keys, outcomes, strict=True):
        collect(report, key[0], outcome, groups[key], numbers)

    return report


def write_notices(notices: list[str]) -> None:
    notices_path = os.environ.get(NOTICES_VARIABLE, "")

    if not notices:
        return

    if not notices_path:
        print("\n".join(notices), file=sys.stderr)
        return

    with open(notices_path, "a") as notices_file:
        notices_file.write("".join(notice + "\n" for notice in notices))


def current_phase() -> str:
    phase = os.environ.get(PHASE_VARIABLE, "")

    return phase if phase in PHASE_TIMEOUT_SECONDS else DEFAULT_PHASE


def language_header(settings: dict[str, Any]) -> str:
    header = [f"language = {json.dumps(settings['language'])}", f"extensions = {json.dumps(settings.get('extensions', []))}"]
    header += [f"shebangs = {json.dumps(settings['shebangs'])}"] if settings.get("shebangs") else []

    return "\n".join(header)


def scaffold(settings: dict[str, Any]) -> str:
    return language_header(settings) + "\n\n" + settings["template"].strip() + "\n\n[rules]\n"


@functools.cache
def load_formats() -> dict[str, dict[str, Any]]:
    return tomllib.loads(FORMATS_PATH.read_text())


def sample_paths(settings: dict[str, Any], samples: list[str]) -> list[Path]:
    if samples:
        return [Path(sample).resolve() for sample in samples]

    listed = git_value(Path.cwd(), "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    extensions = tuple(settings.get("extensions", ()))

    return [Path(name).resolve() for name in listed if extensions and name.endswith(extensions)][:SAMPLE_FILES]


def linter_settings(command: list[str], format_settings: dict[str, Any], exit_code: int) -> dict[str, Any]:
    program, *rest = command
    location = {"project": [program]} if "/" in program else {"path": program}
    arguments = rest if FILES_PLACEHOLDER in rest else [*rest, FILES_PLACEHOLDER]

    return {"name": Path(program).name, **format_settings, **location, "arguments": arguments, "exit_codes": sorted({0, exit_code})}


def command_candidates(command: list[str]) -> Callable[[int], list[dict[str, Any]]]:
    return lambda exit_code: [{"linter": linter_settings(command, format_settings, exit_code)} for format_settings in load_formats().values()]


def template_candidates(settings: dict[str, Any]) -> Callable[[int], list[dict[str, Any]]]:
    return lambda _exit_code: [tomllib.loads(settings["template"])]


def verified_entry(key: str, settings: dict[str, Any], candidates: Callable[[int], list[dict[str, Any]]], samples: list[Path]) -> dict[str, Any] | None:
    header = {name: settings[name] for name in ("language", "extensions", "shebangs") if name in settings}
    probe = entry_from(key, {**header, **candidates(0)[0]})

    if not samples:
        print(f"No {settings['language']} files here to run {probe.name} on; pass --sample with a file it reports on", file=sys.stderr)
        return None

    invocation = locate(probe, samples[0])

    if not invocation or (invocation.source == "pinned" and not provision(probe)):
        print(f"{probe.name} was not found and could not be installed", file=sys.stderr)
        return None

    files = {str(sample) for sample in samples}
    completed = executed(probe, invocation, arguments_for(probe, invocation, [os.path.relpath(sample, invocation.root) for sample in samples]), PHASE_TIMEOUT_SECONDS[DEFAULT_PHASE])

    for candidate in candidates(completed.returncode):
        entry = entry_from(key, {**header, **candidate, "linter": {**candidate["linter"], "passthrough": [""]}})

        if any(finding.path in files for finding in FORMATS[entry.format](entry, completed, invocation, files).findings):
            return candidate

    print(f"Nothing was written: could not read {probe.name}'s output on {len(samples)} files as a finding. Pass --sample with a file it reports on, or a command that prints SARIF or path:line: message lines with a rule id.\n{output_tail(completed)}", file=sys.stderr)

    return None


def generated(settings: dict[str, Any], linter: dict[str, Any]) -> str:
    lines = [f"{toml_key(name)} = {toml_value(value)}" for name, value in linter.items()]

    return language_header(settings) + "\n\n[linter]\n" + "\n".join(lines) + "\n\n[rules]\n"


def add_language(name: str, command: list[str], samples: list[str]) -> int:
    registered = next((entry for entry in load_registry() if name.lower() in (entry.key, entry.language.lower())), None)

    if registered:
        print(f"{registered.language} already has a registry entry", file=sys.stderr)
        return 1

    languages = load_languages()
    key = next((key for key, settings in languages.items() if name.lower() in (key, settings["language"].lower())), "")
    settings = languages.get(key, {})

    if not settings:
        print(f"No standard linter is known for {name}. Write its registry entry by hand.", file=sys.stderr)
        return 1

    if not command and "template" not in settings:
        print(f"Give the command that lints {settings['language']} files, run on this project's files before anything is written: ai-context linters add {key} -- <linter> <arguments> [{{files}}]", file=sys.stderr)
        return 1

    candidates = command_candidates(command) if command else template_candidates(settings)
    verified = verified_entry(key, settings, candidates, sample_paths(settings, samples))

    if not verified:
        return 1

    target = private_directory() / f"{key}.toml"
    content = generated(settings, verified["linter"]) if command else scaffold(settings)
    entry = entry_from(key, tomllib.loads(content))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    print(f"Wrote {target} for {entry.name}. Map its rule ids to rule names from {RULES_PATH} under [rules].")

    return 0


def git_value(root: Path, *arguments: str) -> str:
    completed = subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, text=True, check=False)

    return completed.stdout.strip() if completed.returncode == 0 else ""


def runner_directory(root: Path, settings: dict[str, Any]) -> Path | None:
    if settings.get("unless_git_config") and git_value(root, "config", settings["unless_git_config"]):
        return None

    if settings.get("git_config"):
        configured = git_value(root, "config", settings["git_config"])
        return root / configured if configured else None

    if settings.get("git_path"):
        return root / git_value(root, "rev-parse", "--git-path", settings["git_path"])

    return root


def runner_texts(root: Path, settings: dict[str, Any]) -> list[str]:
    directory = runner_directory(root, settings)

    if not directory or not directory.is_dir():
        return []

    excluded = settings.get("excluded", ())
    found = [path for pattern in settings.get("files", ()) for path in sorted(directory.glob(pattern))]
    paths = [path for path in found if path.is_file() and not any(path.match(pattern) for pattern in excluded)]
    texts = [path.read_text(errors="replace") for path in paths]
    package = root / "package.json"

    if settings.get("package_key") and package.is_file():
        texts += [json.dumps(parsed_json(package.read_text(), "{").get(settings["package_key"], ""))]

    return [text for text in texts if text.strip('"')]


def hook_runners(root: Path) -> dict[str, list[str]]:
    names = sorted({entry.name for entry in load_registry()})
    runners = {}

    for runner, settings in tomllib.loads(HOOKS_PATH.read_text()).items():
        text = "\n".join(runner_texts(root, settings))

        if text:
            runners[runner] = [name for name in names if re.search(rf"\b{re.escape(name)}\b", text)]

    return runners


def hooks(directory: str) -> int:
    root = Path(git_value(Path(directory), "rev-parse", "--show-toplevel") or directory)

    for runner, names in hook_runners(root).items():
        print(f"{runner}: {', '.join(names) or 'no registered linter'}")

    return 0


def check(paths: list[str]) -> int:
    paths = owned_paths(paths)
    report = lint(paths, added_line_numbers(), current_phase())
    findings = [finding for path in paths for finding in report.findings.get(path, [])]

    for failure in report.failures:
        print(failure, file=sys.stderr)

    write_notices(report.notices)

    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:MAXIMUM_REPORTED_FINDINGS]))
        return 1

    return LINTER_FAILED if report.failures else 0


def warm_candidates(root: Path) -> list[str]:
    base = git_value(root, "merge-base", "HEAD", "origin/HEAD") or "HEAD"
    changed = git_value(root, "diff", "--name-only", "-z", base).split("\0")
    untracked = git_value(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
    tracked = git_value(root, "ls-files", "-z").split("\0")

    return [str(root / name) for name in dict.fromkeys([*changed, *untracked, *tracked]) if name and (root / name).is_file()]


def warm(directory: str) -> int:
    root_name = git_value(Path(directory), "rev-parse", "--show-toplevel")
    entries = [entry for entry in load_registry() if entry.is_warmed]

    if os.environ.get(SWITCH_VARIABLE) == "off" or not root_name or not entries:
        return 0

    stop_groups_on_signal()

    lock_path = state_home() / f"warm-{root_hash(Path(root_name))}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with lock_path.open("w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0

        warm_root(Path(root_name), entries)

    return 0


def warm_root(root: Path, entries: list[Entry]) -> None:
    candidates = [path for path in warm_candidates(root) if any(entry.matches(path) for entry in entries)]

    for (entry, invocation), files in grouped(owned_paths(candidates[:SAMPLE_FILES]), Report()).items():
        if not entry.is_warmed or (invocation.source == "pinned" and not is_provisioned(entry)):
            continue

        relative_files = [os.path.relpath(file, invocation.root) for file in files]

        with suppress(subprocess.TimeoutExpired, OSError):
            executed(entry, invocation, arguments_for(entry, invocation, relative_files), PHASE_TIMEOUT_SECONDS[DEFAULT_PHASE])


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="ai-context linters", description="Run the personal linters, or add a language to their registry.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="lint files, reporting findings on the lines listed in $ADDED_LINES").add_argument("paths", nargs="*")
    adding = commands.add_parser("add", help="write a registry entry for a language from its linter command, after reading its output on the project's files")
    adding.add_argument("language")
    adding.add_argument("--sample", action="append", default=[], help="a file the linter reports on (default: the project's files in that language)")
    commands.add_parser("hooks", help="list the project's commit hook runners and the registered linters they run").add_argument("directory", nargs="?", default=".")
    commands.add_parser("warm", help="run the linters marked warm on the project's changed files to fill their caches").add_argument("directory", nargs="?", default=".")
    separator = arguments.index("--") if "--" in arguments else len(arguments)
    options = parser.parse_args(arguments[:separator])

    if options.command == "add":
        return add_language(options.language, arguments[separator + 1 :], options.sample)

    if options.command == "hooks":
        return hooks(options.directory)

    if options.command == "warm":
        return warm(options.directory)

    return check(options.paths)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
