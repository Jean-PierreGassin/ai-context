from __future__ import annotations

import contextlib
import fnmatch
import itertools
import os
import pathlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, TypeVar

from agent_hooks import added_lines, locations, repository

Item = TypeVar("Item")
PHASES = {"edit", "format", "turn", "handoff"}
CHECK_FIELDS = 4
PARALLEL_CHECK_PHASES = {"edit", "turn"}
CHECK_TIMEOUT_SECONDS = {"edit": 150, "format": 150, "turn": 150, "handoff": 600}
REPORTED_OUTPUT_LINES = 40
LABELLED_FILES = 3
COMMAND_SEPARATOR = re.compile(r";|&&|\|\||\|")
REDIRECT = re.compile(r"^\d*[<>]")
FILES_VARIABLE = re.compile(r"\$\{?\w+\}?")
COMMAND_PREFIXES = {"!", "nice", "env", "exec", "command", "time", "timeout"}
INTERPRETER = re.compile(r"python[\d.]*|php|node|bash|sh|zsh|ruby|perl|bun|deno")
SHELL_WORDS = {"true", "false", "exit", "echo", "printf", "[", "[[", "test", ":", "for", "do", "done", "if", "then", "else", "fi", "while"}
SKIPPED_EXIT_CODES = {0, 126, 127}
CHECKS_DIRECTORY = pathlib.Path(__file__).resolve().parents[2] / "checks"
LINTERS_PATH = CHECKS_DIRECTORY.parent / "linters" / "linters.py"
SIGNAL_EXIT_BASE = 128
STOP_GRACE_SECONDS = 1
LIVE_CHECKS: set[int] = set()
LIVE_CHECKS_LOCK = threading.RLock()


@dataclass(frozen=True)
class Check:
    phase: str
    repository: str
    pattern: str
    command: str


LINTERS_MINIMUM_PYTHON = (3, 11)
NEWEST_PYTHON_MINOR = 30
FALLBACK_PYTHON = "python3"


def linters_python() -> str:
    if sys.version_info >= LINTERS_MINIMUM_PYTHON and sys.executable:
        return sys.executable

    candidates = (shutil.which(f"python3.{minor}") for minor in range(NEWEST_PYTHON_MINOR, LINTERS_MINIMUM_PYTHON[1] - 1, -1))

    return next((candidate for candidate in candidates if candidate), FALLBACK_PYTHON)


PYTHON_INTERPRETER = linters_python()
PYTHON_FLAGS = ["-I", *(["-X", "pycache_prefix=" + sys.pycache_prefix] if sys.pycache_prefix else ["-B"])]
PYTHON_COMMAND = shlex.join([PYTHON_INTERPRETER, *PYTHON_FLAGS])
STYLE_CHECK_COMMAND = PYTHON_COMMAND + " " + shlex.quote(str(CHECKS_DIRECTORY / "style-check.py")) + " $FILES"
BUNDLED_CHECKS = [Check("edit", "*", "*", STYLE_CHECK_COMMAND)]
HANDOFF_STYLE_CHECK = Check("handoff", "*", "*", STYLE_CHECK_COMMAND)
TURN_STYLE_CHECK = Check("turn", "*", "*", STYLE_CHECK_COMMAND)


@dataclass(frozen=True)
class Config:
    environment: str
    checks: list[Check]


def load_config() -> Config:
    config_path = locations.config_file("verify-changes")

    if not config_path.is_file():
        return Config("", list(BUNDLED_CHECKS))

    environment = ""
    checks = list(BUNDLED_CHECKS)

    for line in config_path.read_text().splitlines():
        parts = line.split(None, CHECK_FIELDS - 1)

        if parts[:1] == ["env"]:
            environment = line.split(None, 1)[1] if len(parts) > 1 else ""
            continue

        if len(parts) == CHECK_FIELDS and parts[0] in PHASES:
            checks.append(Check(*parts))

    return Config(environment, checks)


def matching_checks(config: Config, phase: str, root: str, files: list[str]) -> Iterator[tuple[Check, list[str]]]:
    name = repository.repository_name(root)

    for check in config.checks:
        if check.phase != phase or not fnmatch.fnmatch(name, check.repository):
            continue

        matching_files = [file for file in files if fnmatch.fnmatch(file, check.pattern)]

        if matching_files:
            yield check, matching_files


def stop_group(group: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(group, signal.SIGTERM)


def stopped(signal_number: int, _frame: object) -> None:
    with LIVE_CHECKS_LOCK:
        for group in list(LIVE_CHECKS):
            stop_group(group)

    os._exit(SIGNAL_EXIT_BASE + signal_number)


def stop_checks_on_signal() -> None:
    if threading.current_thread() is threading.main_thread():
        for signal_number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signal_number, stopped)


def run_grouped(command: list[str], timeout: float, **options: Any) -> subprocess.CompletedProcess[str]:
    with LIVE_CHECKS_LOCK:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True, **options)
        LIVE_CHECKS.add(process.pid)

    try:
        with process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                stop_group(process.pid)

                try:
                    process.communicate(timeout=STOP_GRACE_SECONDS)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(process.pid, signal.SIGKILL)
                    process.communicate()

                raise
    finally:
        with LIVE_CHECKS_LOCK:
            LIVE_CHECKS.discard(process.pid)

    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def run_check(config: Config, root: str, check: Check, files: list[str], environment: dict[str, str]) -> str:
    quoted_files = " ".join(shlex.quote(file) for file in files)
    script = check.command.replace("$FILES", quoted_files)
    script = script.replace("$FILE", quoted_files)
    prefix = config.environment + " >/dev/null 2>&1; " if config.environment else ""
    timeout_seconds = CHECK_TIMEOUT_SECONDS[check.phase]

    try:
        completed = run_grouped(
            ["nice", "-n", "10", "bash", "-c", prefix + script],
            timeout_seconds,
            cwd=root,
            env={**os.environ, **environment, "VERIFY_CHANGES_PHASE": check.phase},
        )
    except subprocess.TimeoutExpired:
        return check.command + ": timed out after " + str(timeout_seconds) + "s"
    except OSError:
        return ""

    if completed.returncode in SKIPPED_EXIT_CODES:
        return ""

    output = completed.stdout + completed.stderr
    output_lines = output.strip().splitlines()

    return check_label(check, files) + ":\n" + "\n".join(output_lines[-REPORTED_OUTPUT_LINES:])


def segment_tool(segment: str) -> str:
    words = [word.strip("'\"") for word in segment.split() if not REDIRECT.match(word)]
    command_words = list(itertools.dropwhile(lambda word: word in COMMAND_PREFIXES or "=" in word, words))

    if not command_words:
        return ""

    tool_name = os.path.basename(command_words[0])
    arguments = [word for word in command_words[1:] if not word.startswith("-") and "=" not in word and not FILES_VARIABLE.fullmatch(word)]

    return os.path.basename(arguments[0]) if INTERPRETER.fullmatch(tool_name) and arguments else tool_name


def check_label(check: Check, files: list[str]) -> str:
    tools = [segment_tool(segment) for segment in COMMAND_SEPARATOR.split(check.command)]
    named = [tool for tool in tools if tool and tool not in SHELL_WORDS]
    tool_name = named[-1] if named else check.command.split()[0]
    more = len(files) - LABELLED_FILES
    shown = ", ".join(files[:LABELLED_FILES]) + (f" and {more} more" if more > 0 else "")

    return f"{tool_name} on {shown}"


def in_parallel(run: Callable[[Item], list[str]], items: list[Item]) -> list[str]:
    results: list[list[str]] = [[] for _item in items]
    errors: list[BaseException] = []

    def run_into(index: int, item: Item) -> None:
        try:
            results[index] = run(item)
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=run_into, args=(index, item)) for index, item in enumerate(items)]

    for thread in threads:
        thread.start()

    for thread in threads:
        thread.join()

    if errors:
        raise errors[0]

    return [result for item_results in results for result in item_results]


def repository_failures(config: Config, phase: str, root: str, files: list[str], environment: dict[str, str]) -> list[str]:
    checks = list(matching_checks(config, phase, root, files))

    def run(match: tuple[Check, list[str]]) -> list[str]:
        failure = run_check(config, root, match[0], match[1], environment)

        return [failure] if failure else []

    if phase in PARALLEL_CHECK_PHASES:
        return in_parallel(run, checks)

    return [failure for match in checks for failure in run(match)]


def failures(config: Config, phase: str, changes: dict[str, list[str]], environment: dict[str, str] | None = None) -> list[str]:
    check_environment = environment or {}

    return in_parallel(lambda change: repository_failures(config, phase, change[0], change[1], check_environment), list(changes.items()))


def added_lines_file(added: dict[str, list[added_lines.AddedLine]]) -> str:
    listing = [file + ":" + str(added_line.number) for file, lines in added.items() for added_line in lines]
    handle, path = tempfile.mkstemp(prefix="added-lines-", suffix=".txt")

    with os.fdopen(handle, "w") as output:
        output.write("\n".join(listing) + ("\n" if listing else ""))

    return path


def run_with_added_lines(added: dict[str, list[added_lines.AddedLine]], run: Callable[[dict[str, str]], list[str]]) -> list[str]:
    listing_path = added_lines_file(added)

    try:
        return run({"ADDED_LINES": listing_path})
    finally:
        os.unlink(listing_path)
