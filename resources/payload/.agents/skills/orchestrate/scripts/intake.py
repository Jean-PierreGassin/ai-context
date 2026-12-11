#!/usr/bin/env python3
from __future__ import annotations

import datetime
import importlib
import json
import os
import pathlib
import shlex
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any

INSTALL_ROOT_DEPTH = 4
SCRIPT_PATH = pathlib.Path(__file__).resolve()
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
sys.path.insert(0, str(SCRIPT_PATH.parents[INSTALL_ROOT_DEPTH] / ".agents" / "hooks"))
sys.path.insert(0, str(SCRIPT_PATH.parent))

board = importlib.import_module("board")
locations = importlib.import_module("agent_hooks.locations")
state = importlib.import_module("agent_hooks.state")

READS_NAME = "intake-reads"
ARRIVALS_NAME = "intake-arrivals"
COMMAND_KIND = "command"
ISSUES_KIND = "issues"
JIRA_KIND = "jira"
SECONDS_PER_MINUTE = 60
RUN_LIMIT_MINUTES = 60
SOURCE_USAGE = "intake lines are `intake jira <browse url> <jql>`, `intake github <search>`, `intake issues <account>` or `intake command <name> <every minutes> '<command>'`"
USAGE = "usage: intake.py"
USAGE_STATUS = 2


@dataclass(frozen=True)
class Reading:
    items: list[tuple[str, str]] | None
    problem: str = ""


def run_json(command: list[str]) -> Any:
    command_timeout_seconds = 60

    try:
        ran = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=command_timeout_seconds, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None

    if ran.returncode != 0:
        return None

    try:
        return json.loads(ran.stdout)
    except json.JSONDecodeError:
        return None


def jira_items(browse_url: str, query: str) -> list[tuple[str, str]] | None:
    found = run_json(["acli", "jira", "workitem", "search", "--jql", query, "--fields", "key,summary,status", "--paginate", "--json"])

    if not isinstance(found, list):
        return None

    return [jira_item(browse_url, item) for item in found if isinstance(item, dict) and item.get("key")]


def jira_item(browse_url: str, item: dict[str, Any]) -> tuple[str, str]:
    fields = item.get("fields") or {}
    status = (fields.get("status") or {}).get("name", "")

    return "jira:" + item["key"], board.SEPARATOR.join(["jira", item["key"] + " " + status, fields.get("summary", ""), browse_url.rstrip("/") + "/" + item["key"]])


def github_items(query: str) -> list[tuple[str, str]] | None:
    github_page_size = "100"
    found = run_json(["gh", "api", "-X", "GET", "search/issues", "-f", "q=" + query, "-f", "sort=updated", "-f", "order=desc", "-f", "per_page=" + github_page_size])

    if not isinstance(found, dict) or not isinstance(found.get("items"), list):
        return None

    return [("github:" + item["html_url"], board.SEPARATOR.join(["github", item.get("title", ""), item["html_url"]])) for item in found["items"] if item.get("html_url")]


def is_recent(text: Any) -> bool:
    active_days = 30

    if not isinstance(text, str):
        return False

    return datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(text) <= datetime.timedelta(days=active_days)


def signed_in_account() -> str:
    found = run_json(["gh", "api", "user"])

    return str(found.get("login") or "") if isinstance(found, dict) else ""


def issue_items(account: str) -> list[tuple[str, str]] | None:
    if signed_in_account().lower() != account.lower():
        return None

    query = "is:issue is:open archived:false user:" + account
    page_size = "per_page=100"
    pages = run_json(["gh", "api", "-X", "GET", "search/issues", "-f", "q=" + query, "-f", page_size, "--paginate", "--slurp"])
    repositories = run_json(["gh", "api", "-X", "GET", "user/repos", "-f", "affiliation=owner", "-f", "sort=pushed", "-f", page_size])

    if not isinstance(pages, list) or not isinstance(repositories, list) or any(page.get("incomplete_results") for page in pages):
        return None

    issues = [issue for page in pages for issue in page.get("items", [])]
    pushed_recently = {repository["full_name"] for repository in repositories if is_recent(repository.get("pushed_at"))}

    return [("issue:" + issue["html_url"], issue_line(account, issue, pushed_recently)) for issue in issues]


def issue_line(account: str, issue: dict[str, Any], pushed_recently: set[str]) -> str:
    author = str((issue.get("user") or {}).get("login") or "")
    repository = issue["repository_url"].partition("/repos/")[2]

    if repository not in pushed_recently or not is_recent(issue.get("updated_at")):
        return ""

    verdict = "start" if author.lower() == account.lower() else "ask first, written by " + author
    title = issue.get("title", "").replace(board.SEPARATOR.strip(), "/")

    return board.SEPARATOR.join(["issue", verdict, title, issue["html_url"]])


def intake_directory() -> pathlib.Path:
    return locations.state_directory(board.STATE_NAME) / "intake"


def run_directory(name: str) -> pathlib.Path:
    return intake_directory() / "runs" / board.area_slug(name)


def start_command(directory: pathlib.Path, command: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)

    for leftover in ("status", "out", "err"):
        (directory / leftover).unlink(missing_ok=True)

    (directory / "started-at").write_text(str(time.time()))
    output, errors, status = (shlex.quote(str(directory / name)) for name in ("out", "err", "status"))
    script = "(" + command + ") > " + output + " 2> " + errors + "; echo $? > " + status + ".tmp && mv " + status + ".tmp " + status
    started = subprocess.Popen(["sh", "-c", script], cwd=pathlib.Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    (directory / "running").write_text(str(started.pid))


def is_our_run(directory: pathlib.Path, process_id: str) -> bool:
    if not process_id.isdigit():
        return False

    listed = subprocess.run(["ps", "-ww", "-o", "command=", "-p", process_id], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)

    return listed.returncode == 0 and str(directory) in listed.stdout


def stop_run(process_id: str) -> None:
    try:
        os.killpg(int(process_id), signal.SIGTERM)
    except ProcessLookupError:
        pass


def finished_reading(name: str, directory: pathlib.Path) -> Reading:
    files = {file_name: directory / file_name for file_name in ("status", "out", "err", "running")}
    status, output, errors = (files[file_name].read_text(errors="replace") if files[file_name].exists() else "" for file_name in ("status", "out", "err"))

    for path in files.values():
        path.unlink(missing_ok=True)

    if status.strip() != "0":
        reason = ([line.strip() for line in errors.splitlines() if line.strip()] or ["exit " + status.strip()])[-1]
        return Reading(None, "could not read " + name + ": " + reason)

    lines = dict.fromkeys(line.strip() for line in output.splitlines() if line.strip())

    return Reading([(line, board.SEPARATOR.join([name, line])) for line in lines])


def ended_run_problem(directory: pathlib.Path) -> str:
    running = directory / "running"
    process_id = running.read_text().strip()

    if not is_our_run(directory, process_id):
        return "its last run stopped without finishing"

    if time.time() - float((directory / "started-at").read_text() or 0) < RUN_LIMIT_MINUTES * SECONDS_PER_MINUTE:
        return ""

    stop_run(process_id)

    return "its last run took over " + str(RUN_LIMIT_MINUTES) + " minutes, so it was stopped"


def command_reading(name: str, every_minutes: str, command: str) -> Reading:
    directory = run_directory(name)

    if (directory / "status").exists():
        return finished_reading(name, directory)

    if (directory / "running").exists():
        problem = ended_run_problem(directory)

        if (directory / "status").exists():
            return finished_reading(name, directory)

        if not problem:
            return Reading(None)

        start_command(directory, command)
        return Reading(None, "could not read " + name + ": " + problem)

    started = directory / "started-at"

    if not started.exists() or time.time() - float(started.read_text() or 0) >= int(every_minutes) * SECONDS_PER_MINUTE:
        start_command(directory, command)

    return Reading(None)


def words_of(line: str) -> list[str]:
    try:
        return shlex.split(line, comments=True)
    except ValueError:
        return []


def repeated_names(parsed: list[tuple[int, list[str]]]) -> dict[int, str]:
    command_lines = [(number, words[1]) for number, words in parsed if well_formed(words) and words[0] == COMMAND_KIND]

    return {number: name for index, (number, name) in enumerate(command_lines) if board.area_slug(name) in {board.area_slug(earlier) for _, earlier in command_lines[:index]}}


def sources() -> tuple[list[tuple[str, list[str]]], list[str]]:
    intake_keyword = "intake"
    numbered = [(number, line) for number, line in enumerate(locations.config_lines(board.STATE_NAME), start=1) if line.split(maxsplit=1)[:1] == [intake_keyword]]
    parsed = [(number, words_of(line)[1:]) for number, line in numbered]
    repeated = repeated_names(parsed)
    well_formed_sources = [(words[0], words[1:]) for number, words in parsed if well_formed(words) and number not in repeated]
    tracks_work_in_jira = any(line.split()[1:2] == [JIRA_KIND] for _, line in numbered)
    valid = [(kind, arguments) for kind, arguments in well_formed_sources if not (tracks_work_in_jira and kind == ISSUES_KIND)]
    invalid = ["line " + str(number) + ": " + SOURCE_USAGE for number, words in parsed if not well_formed(words)]
    invalid += ["line " + str(number) + ": command source " + name + " is already named on an earlier line" for number, name in repeated.items()]

    return valid, invalid


def well_formed(words: list[str]) -> bool:
    source_argument_counts = {JIRA_KIND: 2, "github": 1, ISSUES_KIND: 1, COMMAND_KIND: 3}

    if not words or source_argument_counts.get(words[0]) != len(words) - 1:
        return False

    return words[0] != COMMAND_KIND or words[2].isdigit()


def fetch(kind: str, arguments: list[str]) -> Reading:
    if kind == COMMAND_KIND:
        return command_reading(*arguments)

    readers = {JIRA_KIND: jira_items, "github": github_items, ISSUES_KIND: issue_items}
    items = readers[kind](*arguments)

    return Reading(items, "" if items is not None else "could not read " + source_key(kind, arguments))


def source_key(kind: str, arguments: list[str]) -> str:
    return " ".join([kind, *(arguments[:1] if kind == COMMAND_KIND else arguments)])


def source_name(kind: str, arguments: list[str]) -> str:
    return arguments[0] if kind == COMMAND_KIND else kind


def record_reads(reads: dict[str, Any], names: dict[str, str], read_keys: set[str]) -> None:
    for key in set(reads) - set(names):
        del reads[key]

    reads.update({key: {"source": names[key], "read_at": time.time()} for key in read_keys})


def record_arrivals(log: dict[str, Any], arrivals: list[tuple[str, str]]) -> None:
    arrivals_kept_seconds = datetime.timedelta(days=7).total_seconds()
    kept_after = time.time() - arrivals_kept_seconds
    log["items"] = [*(item for item in log.get("items", []) if item.get("at", 0) >= kept_after), *({"at": time.time(), "source": source, "line": line} for source, line in arrivals)]


def take_arrivals(seen: dict[str, Any], read: dict[str, list[tuple[str, str]]], configured_keys: set[str]) -> list[tuple[str, str]]:
    arrivals = [(key, line) for key, items in read.items() if isinstance(seen.get(key), list) for identity, line in items if line and identity not in seen[key]]

    for key in set(seen) - configured_keys:
        del seen[key]

    kept = {key: seen.get(key) or [] if key.startswith(ISSUES_KIND + " ") else [] for key in read}
    seen.update({key: list(dict.fromkeys([*kept[key], *(identity for identity, _ in items)])) for key, items in read.items()})

    return arrivals


def main(arguments: list[str]) -> int:
    seen_name = "intake-seen"

    if arguments:
        print(USAGE, file=sys.stderr)
        return USAGE_STATUS

    configured, invalid = sources()

    if not configured and not invalid:
        print("intake: nothing to read yet; run setup.py to set this machine up", file=sys.stderr)
        return 1

    names = {source_key(kind, source_arguments): source_name(kind, source_arguments) for kind, source_arguments in configured}
    fetched = {source_key(kind, source_arguments): fetch(kind, source_arguments) for kind, source_arguments in configured}
    read = {key: reading.items for key, reading in fetched.items() if reading.items is not None}
    fresh = list(dict.fromkeys(state.JsonStore(board.STATE_NAME, seen_name, intake_directory()).update(lambda seen: take_arrivals(seen, read, set(fetched)))))
    state.JsonStore(board.STATE_NAME, READS_NAME, intake_directory()).update(lambda reads: record_reads(reads, names, set(read)))
    state.JsonStore(board.STATE_NAME, ARRIVALS_NAME, intake_directory()).update(lambda log: record_arrivals(log, [(names[key], line) for key, line in fresh]))
    problems = [*invalid, *(reading.problem for reading in fetched.values() if reading.problem)]

    print(*(line for _, line in fresh), sep="\n", end="\n" if fresh else "")
    print(*("intake: " + problem for problem in problems), sep="\n", end="\n" if problems else "", file=sys.stderr)

    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
