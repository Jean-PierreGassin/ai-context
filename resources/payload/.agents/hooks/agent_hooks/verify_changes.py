from __future__ import annotations

import collections
import contextlib
import fnmatch
import hashlib
import os
import pathlib
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from agent_hooks import (
    added_lines,
    andon,
    background_tasks,
    completion,
    edits,
    event,
    evidence,
    handoff_passes,
    health,
    kept_findings,
    proof,
    repository,
    ticket_state,
    tool_changes,
    transcript,
    weakening,
)
from agent_hooks.branch_changes import added_on_branch, changed_since, content_fingerprint, file_digest, file_stamps, head, merge_base, not_moved_on_branch, session_files
from agent_hooks.check_runner import (
    FALLBACK_PYTHON,
    HANDOFF_STYLE_CHECK,
    LINTERS_PATH,
    PYTHON_FLAGS,
    PYTHON_INTERPRETER,
    TURN_STYLE_CHECK,
    Check,
    Config,
    failures,
    load_config,
    matching_checks,
    run_check,
    run_with_added_lines,
    stop_checks_on_signal,
)
from agent_hooks.reported_once import ReportedOnce
from agent_hooks.state import JsonStore
from agent_hooks.tool_changes import FileChange

NOTICES_VARIABLE = "VERIFY_CHANGES_NOTICES"
REENTRY_VARIABLE = "AGENTS_LINTERS_ACTIVE"
ROOT_KEY_LENGTH = 16
KEPT_LINK_LABELS = 500
STYLE_FINDINGS_SHOWN = 15
TOOL_USE_MARKER = b'"type":"tool_use"'
FINDING_LOCATION = re.compile(r"^- (.*?:\d+) ")


@dataclass(frozen=True)
class Settings:
    config: Config
    weakening_rules: weakening.Rules
    response_rules: list[completion.ResponseRule]


def turn_state(hook_event: dict[str, Any]) -> JsonStore:
    return JsonStore("verify-changes", event.agent_name(hook_event))


def turn_reported(hook_event: dict[str, Any]) -> ReportedOnce:
    return ReportedOnce("verify-changes", event.agent_name(hook_event) + "-turn")


def response_retry(hook_event: dict[str, Any]) -> JsonStore:
    return JsonStore("verify-changes", event.session_name(hook_event) + "-response-retry")


def line_key(file: str, line: added_lines.AddedLine) -> str:
    return file + "\n" + line.text


def handoff_reported(root: str, kind: str = "handoff-") -> ReportedOnce:
    return ReportedOnce("verify-changes", kind + hashlib.sha256(root.encode()).hexdigest()[:ROOT_KEY_LENGTH])


def reported_line_keys(failure: str, added: dict[str, list[added_lines.AddedLine]]) -> list[str]:
    keys = {file + ":" + str(line.number): line_key(file, line) for file, lines in added.items() for line in lines}
    locations_found = [FINDING_LOCATION.match(finding) for finding in failure.splitlines()]
    strict = kept_findings.strict_locations(failure)

    return [keys[location.group(1)] for location in locations_found if location and location.group(1) in keys and location.group(1) not in strict]


def style_failures(
    config: Config,
    root: str,
    files: list[str],
    added: dict[str, list[added_lines.AddedLine]],
    check: Check = HANDOFF_STYLE_CHECK,
) -> tuple[list[str], int]:
    reported = handoff_reported(root)
    unreported_keys = set(reported.unreported([line_key(file, line) for file, lines in added.items() for line in lines]))
    unreported = {file: [line for line in lines if line_key(file, line) in unreported_keys] for file, lines in added.items()}
    skipped_count = sum(len(lines) for lines in added.values()) - sum(len(lines) for lines in unreported.values())

    if not any(unreported.values()):
        return [], skipped_count

    check_results = run_with_added_lines(unreported, lambda environment: [run_check(config, root, check, files, environment)])
    new_failures = [failure for failure in check_results if failure]

    for failure in new_failures:
        keys = reported_line_keys(failure, unreported)
        reported.keep_new(keys)

    return new_failures, skipped_count


def branch_failures(config: Config, root: str, base: str, files: list[str]) -> tuple[list[str], int]:
    added = added_on_branch(root, base, files)
    configured_failures = run_with_added_lines(added, lambda environment: failures(config, "handoff", {root: files}, environment))
    found_style_failures, skipped_count = style_failures(config, root, files, added)

    return configured_failures + found_style_failures, skipped_count


def handoff_notes(root: str) -> str:
    notices = new_notices(handoff_reported(root, "handoff-notices-"))

    return "".join("\n" + notice for notice in notices)


def run_handoff(config: Config) -> int:
    root = repository.toplevel(os.getcwd())

    if not root:
        print("Not inside a git repository")
        return 1

    started_at = time.time()
    base = merge_base(root)
    files = changed_since(root, base)
    handoff_failures, skipped_count = branch_failures(config, root, base, files) if files else ([], 0)

    if handoff_failures:
        print("Handoff checks failed:\n\n" + "\n\n".join(handoff_failures) + handoff_notes(root))
        return 1

    handoff_passes.record(root, started_at)
    proof.record(proof.committed_head(root), proof.HANDOFF)
    skipped_note = "; " + str(skipped_count) + " line(s) with style findings reported before were not checked again" if skipped_count else ""
    print("Handoff checks passed on " + str(len(files)) + " changed file(s)" + skipped_note + handoff_notes(root))

    return 0


def is_watched(settings: Settings, root: str) -> bool:
    name = repository.repository_name(root)
    has_checks = any(fnmatch.fnmatch(name, check.repository) for check in settings.config.checks)

    return has_checks or settings.weakening_rules.covers(name)


def edited_roots_store(hook_event: dict[str, Any]) -> JsonStore:
    return JsonStore("verify-changes", event.session_name(hook_event) + "-edited-roots")


def editing_agent(hook_event: dict[str, Any]) -> str:
    return event.file_safe(str(hook_event.get("agent_id") or ""))


def remember_change(hook_event: dict[str, Any], change: FileChange) -> None:
    edits.record(event.session_name(hook_event), change.root)

    def add_root(stored: dict[str, Any]) -> None:
        roots = stored.setdefault(editing_agent(hook_event), [])

        if change.root not in roots:
            roots.append(change.root)

    edited_roots_store(hook_event).update(add_root)

    def add_file(stored: dict[str, Any]) -> None:
        files = stored.setdefault("changes", {}).setdefault(change.root, [])

        if change.file not in files:
            files.append(change.file)

    turn_state(hook_event).update(add_file)


def edit_added_lines(change: FileChange) -> list[added_lines.AddedLine]:
    base = merge_base(change.root)
    branch_lines = not_moved_on_branch(change.root, base, change.file) if base else {}

    if change.file not in branch_lines:
        return change.added_lines.not_moved

    added_on_branch_numbers = {line.number for line in branch_lines[change.file]}

    return [line for line in change.added_lines.not_moved if line.number in added_on_branch_numbers]


def edit_report(config: Config, hook_event: dict[str, Any], change: FileChange) -> str:
    all_failures = run_with_added_lines({change.file: edit_added_lines(change)}, lambda environment: failures(config, "edit", {change.root: [change.file]}, environment))
    edit_failures = ReportedOnce("verify-changes", event.session_name(hook_event)).keep_new_findings(all_failures, [change.root])

    if not edit_failures:
        return ""

    kept_findings.remember(event.session_name(hook_event), change.root, edit_failures)

    return "Checks failed on " + change.file + ". Fix them before moving on:\n\n" + "\n\n".join(edit_failures)


def weakening_report(settings: Settings, hook_event: dict[str, Any], change: FileChange) -> str:
    weakening_findings = weakening.findings(settings.weakening_rules, event.session_name(hook_event), change)

    if not weakening_findings:
        return ""

    return "These changes weaken how the work is verified. Undo each one, or say in one line why it is needed:\n- " + "\n- ".join(weakening_findings)


def capture_before_tool(settings: Settings, hook_event: dict[str, Any]) -> None:
    tool_changes.capture_before_edit(hook_event, lambda root: is_watched(settings, root))


def run_edit(settings: Settings, hook_event: dict[str, Any]) -> None:
    change = tool_changes.change_after_edit(hook_event)

    if not change:
        return

    remember_change(hook_event, change)
    reports = [edit_report(settings.config, hook_event, change), weakening_report(settings, hook_event, change)]
    reasons = [report for report in reports if report]

    if reasons:
        event.block("\n\n".join(reasons))


def existing_changes(stored: dict[str, Any]) -> dict[str, list[str]]:
    changes = {root: [file for file in files if os.path.isfile(os.path.join(root, file))] for root, files in stored.get("changes", {}).items()}

    return {root: files for root, files in changes.items() if files}


def unverified_edits(config: Config, session: str) -> dict[str, float]:
    unverified = {}

    for root, edited_at in edits.last_edits(session).items():
        if edited_at <= handoff_passes.last_pass(root) or not os.path.isdir(root):
            continue

        if any(matching_checks(config, "handoff", root, changed_since(root, merge_base(root)))):
            unverified[root] = edited_at

    return unverified


def handoff_claims_report(config: Config, hook_event: dict[str, Any], claims: list[str], asks_for_evidence: bool) -> str:
    session = event.session_name(hook_event)
    unverified = unverified_edits(config, session)

    if not unverified:
        return ""

    report_key = "unverified " + " ".join(root + "@" + str(edited_at) for root, edited_at in sorted(unverified.items()))

    if not ReportedOnce("verify-changes", session).is_first(report_key):
        return ""

    repository_names = sorted(repository.repository_name(root) for root in unverified)

    return completion.claims_report(claims, repository_names, asks_for_evidence)


def claims_reports(config: Config, hook_event: dict[str, Any], message: str) -> list[str]:
    claims = andon.completion_claims(message)

    if not claims:
        return []

    needs_evidence = not hook_event.get("agent_id") and not evidence.answers_question(transcript.read(str(hook_event.get("transcript_path") or "")))
    evidence_report = evidence.report(hook_event, claims, message) if needs_evidence else ""
    reports = [handoff_claims_report(config, hook_event, claims, needs_evidence and not evidence_report), evidence_report]

    return [report for report in reports if report]


def response_rules_reports(settings: Settings, hook_event: dict[str, Any], message: str, has_edits: bool) -> list[str]:
    retry = response_retry(hook_event)
    linked_store = JsonStore("verify-changes", event.session_name(hook_event) + "-linked")
    linked_earlier = linked_store.load().get("labels", [])
    labels = completion.linked_labels(message)

    if labels:
        linked_store.merge({"labels": sorted({*linked_earlier, *labels})[-KEPT_LINK_LABELS:]})

    if hook_event.get("stop_hook_active") and retry.load():
        retry.clear()
        return []

    report = completion.response_rules_report(message, settings.response_rules, has_edits, linked_earlier)

    if not report:
        return []

    retry.merge({"pending": True})

    return [report]


def completion_reports(settings: Settings, hook_event: dict[str, Any], has_edits: bool) -> list[str]:
    message = hook_event.get("last_assistant_message") or ""

    if not message:
        return []

    ticket_reports = ticket_state.reports(hook_event, edited_roots_store(hook_event).load()) if andon.completion_claims(message) else []

    return claims_reports(settings.config, hook_event, message) + ticket_reports + response_rules_reports(settings, hook_event, message, has_edits)


def turn_style_store(hook_event: dict[str, Any]) -> JsonStore:
    return JsonStore("verify-changes", event.agent_name(hook_event) + "-turn-style")


def finished_subagents(hook_event: dict[str, Any], edited_roots: dict[str, list[str]], current: background_tasks.Snapshot) -> list[str]:
    own_agent = editing_agent(hook_event)
    candidates = [agent for agent in edited_roots if agent and agent != own_agent]

    if not candidates:
        return []

    transcript = pathlib.Path(str(hook_event.get("transcript_path") or ""))
    paused = background_tasks.paused_agents(current)
    ended = set(background_tasks.task_store(hook_event).load().get("ended", []))

    return sorted(agent for agent in candidates if agent not in paused and background_tasks.has_finished(transcript, agent, ended))


def session_roots(hook_event: dict[str, Any], edited_roots: dict[str, list[str]], finished: list[str]) -> list[str]:
    cwd = str(hook_event.get("cwd") or "")
    roots = {repository.toplevel(cwd)} if cwd and os.path.isdir(cwd) else set()
    agents = [editing_agent(hook_event), *finished]
    roots.update(root for agent in agents for root in edited_roots.get(agent, []) if os.path.isdir(root))

    return sorted(root for root in roots if root)


def shown_findings(failures_found: list[str]) -> int:
    return sum(line.startswith("- ") for failure in failures_found for line in failure.splitlines())


def remember_starting_state(hook_event: dict[str, Any]) -> None:
    cwd = str(hook_event.get("cwd") or "")
    root = repository.toplevel(cwd) if cwd and os.path.isdir(cwd) else ""

    def add_root(stored: dict[str, Any]) -> None:
        roots = stored.setdefault("roots", {})

        if root not in roots:
            roots[root] = {"baseline": head(root), "fingerprint": content_fingerprint(root), "stamps": file_stamps(root, merge_base(root))}

    if root:
        turn_style_store(hook_event).update(add_root)


def session_style_failures(config: Config, hook_event: dict[str, Any], root: str, previous: dict[str, Any]) -> tuple[list[str], bool]:
    baseline = previous.get("baseline", "")
    stamps = previous.get("stamps", {})
    base = merge_base(root) or baseline or head(root)
    files = [file for file in session_files(root, base, baseline) if stamps.get(file) != file_digest(os.path.join(root, file))]
    added = added_on_branch(root, base, files)
    found, _skipped_count = style_failures(config, root, files, added, TURN_STYLE_CHECK) if files else ([], 0)
    new_failures = ReportedOnce("verify-changes", event.session_name(hook_event)).keep_new_findings(found, [root])

    return new_failures, shown_findings(found) >= STYLE_FINDINGS_SHOWN


def transcript_sizes(hook_event: dict[str, Any]) -> dict[str, int]:
    transcript = pathlib.Path(str(hook_event.get("transcript_path") or ""))
    sizes = {}

    for path, _agent in background_tasks.transcript_files(transcript) if transcript.is_file() else []:
        try:
            sizes[str(path)] = path.stat().st_size
        except OSError:
            continue

    return sizes


def has_tool_use(path: str, start: int, end: int) -> bool:
    try:
        with open(path, "rb") as transcript:
            transcript.seek(start)
            return TOOL_USE_MARKER in transcript.read(end - start)
    except OSError:
        return True


def ran_tools_since(checked: dict[str, int], sizes: dict[str, int]) -> bool:
    if not sizes or not checked:
        return True

    return any(has_tool_use(path, checked.get(path, 0) if checked.get(path, 0) <= size else 0, size) for path, size in sizes.items())


def located(hook_event: dict[str, Any], root: str, failure: str) -> str:
    cwd = str(hook_event.get("cwd") or "")
    is_working_repository = bool(cwd) and os.path.isdir(cwd) and repository.toplevel(cwd) == root

    return failure if is_working_repository else "In " + root + ", " + failure


def turn_style_report(config: Config, hook_event: dict[str, Any], current: background_tasks.Snapshot) -> str:
    if hook_event.get("stop_hook_active"):
        return ""

    store = turn_style_store(hook_event)
    checked = store.load()
    sizes = transcript_sizes(hook_event)
    edited_roots = edited_roots_store(hook_event).load()
    finished = finished_subagents(hook_event, edited_roots, current)
    is_unchanged = checked.get("complete") and checked.get("finished", []) == finished

    if is_unchanged and not ran_tools_since(checked.get("transcripts", {}), sizes):
        return ""

    checked_roots = checked.get("roots", {})
    found = []

    for root in session_roots(hook_event, edited_roots, finished):
        fingerprint = content_fingerprint(root)
        previous = checked_roots.get(root, {})

        if previous.get("fingerprint") == fingerprint:
            continue

        root_failures, is_truncated = session_style_failures(config, hook_event, root, previous)
        kept_findings.remember(event.session_name(hook_event), root, root_failures)
        checked_roots[root] = {**previous, "baseline": previous.get("baseline") or head(root), "fingerprint": "" if is_truncated else fingerprint}
        found += [located(hook_event, root, failure) for failure in root_failures]

    is_complete = all(checked_root.get("fingerprint") for checked_root in checked_roots.values())
    store.merge({"roots": checked_roots, "transcripts": sizes, "complete": is_complete, "finished": finished})

    if not found:
        return ""

    return "The style check flagged new lines on the branch, however they were written:\n\n" + "\n\n".join(found)


def present_findings(config: Config, recorded: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    present = {}

    for root in sorted({entry["root"] for entry in recorded.values()}):
        files = sorted({entry["file"] for entry in recorded.values() if entry["root"] == root and os.path.isfile(os.path.join(root, entry["file"]))})

        if not files:
            continue

        added = added_on_branch(root, merge_base(root), files)
        output = run_with_added_lines(added, lambda environment, root=root, files=files: [run_check(config, root, HANDOFF_STYLE_CHECK, files, environment)])
        current = [finding for failure in output for finding in kept_findings.parse(failure)]
        is_complete = not any(output) or 0 < len(current) < STYLE_FINDINGS_SHOWN

        if not is_complete:
            present.update({entry_key: entry for entry_key, entry in recorded.items() if entry["root"] == root})

        keyed = [(kept_findings.key(root, finding.file, finding.rule, kept_findings.line_text(root, finding.file, finding.number)), finding) for finding in current]
        copies = collections.Counter(finding_key for finding_key, _ in keyed)

        for finding_key, finding in keyed:
            if finding_key in recorded:
                present[finding_key] = kept_findings.with_copies(recorded[finding_key], finding, copies[finding_key])

    return present


def kept_findings_report(config: Config, hook_event: dict[str, Any], has_edits: bool) -> str:
    session = event.session_name(hook_event)
    store = kept_findings.store(session)
    recorded = store.load().get("findings", {})

    if not recorded:
        return ""

    message = hook_event.get("last_assistant_message") or ""
    reasons = kept_findings.listed(message)
    is_handoff = bool(message) and bool(andon.completion_claims(message))
    current = kept_findings.still_present(recorded)
    is_rechecked = has_edits and (is_handoff or any(entry["strict"] for entry in current.values()))
    present = kept_findings.with_reasons(present_findings(config, current) if is_rechecked else current, reasons)
    store.merge({"findings": present})
    unlisted = [entry for entry in present.values() if not entry["strict"] and not entry.get("reason")]

    if hook_event.get("stop_hook_active"):
        return ""

    strict_keys = [entry_key for entry_key, entry in present.items() if entry["strict"]]
    new_strict_keys = ReportedOnce("verify-changes", session + "-strict").keep_new(strict_keys)

    if new_strict_keys:
        return kept_findings.strict_report([present[entry_key] for entry_key in new_strict_keys])

    return kept_findings.handoff_report(unlisted) if is_handoff and unlisted else ""


def format_changes(config: Config, changes: dict[str, list[str]]) -> tuple[str, list[str]]:
    before = {(root, file): file_digest(os.path.join(root, file)) for root, files in changes.items() for file in files}
    format_failures = failures(config, "format", changes)
    formatted = [file for (root, file), digest in before.items() if file_digest(os.path.join(root, file)) != digest]

    return ("Formatted at the end of the turn: " + ", ".join(formatted) if formatted else ""), format_failures


def joined(*reports: str) -> str:
    return "\n\n".join(report for report in reports if report)


def run_turn(settings: Settings, hook_event: dict[str, Any]) -> None:
    state = turn_state(hook_event)
    stored = state.load()
    changes = existing_changes(stored)

    with health.timed("configured checks"):
        formatted, format_failures = format_changes(settings.config, changes) if changes else ("", [])
        turn_failures = format_failures + (failures(settings.config, "turn", changes) if changes else [])

    if turn_failures and hook_event.get("stop_hook_active") and stored.get("blocked"):
        state.clear()
        event.notify(joined(formatted, "Turn checks still fail after one fix attempt:\n\n" + "\n\n".join(turn_failures)))
        return

    new_failures = turn_reported(hook_event).keep_new_findings(turn_failures, list(changes)) if turn_failures else []

    if new_failures:
        state.update(lambda current: current.update({"blocked": True}))
        event.block(joined(formatted, "Checks on the files changed this turn failed. Fix them, or say why one does not apply:\n\n" + "\n\n".join(new_failures)))
        return

    state.clear()

    with health.timed("background"):
        current = background_tasks.snapshot(hook_event)
        background_report = background_tasks.report(hook_event, current)

    with health.timed("style"):
        style_reports = [turn_style_report(settings.config, hook_event, current), kept_findings_report(settings.config, hook_event, bool(changes))]

    with health.timed("completion"):
        found_completion = completion_reports(settings, hook_event, bool(changes))

    reports = joined(*style_reports, *found_completion, background_report)

    if reports:
        event.block(joined(formatted, reports))
    elif formatted:
        event.notify(formatted)


HOOK_PHASES: dict[str, Callable[[Settings, dict[str, Any]], None]] = {
    "before-tool": capture_before_tool,
    "edit": run_edit,
    "turn": run_turn,
}


@contextlib.contextmanager
def collecting_notices() -> Iterator[None]:
    handle, path = tempfile.mkstemp(prefix="verify-changes-notices-", suffix=".txt")
    os.close(handle)
    os.environ[NOTICES_VARIABLE] = path

    try:
        yield
    finally:
        os.environ.pop(NOTICES_VARIABLE, None)
        os.unlink(path)


def new_notices(reported: ReportedOnce) -> list[str]:
    try:
        with open(os.environ.get(NOTICES_VARIABLE, "")) as notices_file:
            notices = [notice for notice in dict.fromkeys(notices_file.read().splitlines()) if notice]
    except OSError:
        return []

    return reported.keep_new(notices) if notices else []


def warm_linters(hook_event: dict[str, Any]) -> int:
    directory = os.environ.get("CLAUDE_PROJECT_DIR") or str(hook_event.get("cwd") or os.getcwd())

    if PYTHON_INTERPRETER == FALLBACK_PYTHON:
        return 0

    with contextlib.suppress(OSError):
        subprocess.Popen(
            [PYTHON_INTERPRETER, *PYTHON_FLAGS, str(LINTERS_PATH), "warm", directory],
            cwd=directory,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    return 0


def main(arguments: list[str]) -> int:
    phase = arguments[0]

    if os.environ.get(REENTRY_VARIABLE):
        return 0

    os.environ[REENTRY_VARIABLE] = "1"

    if phase == "session-start":
        hook_event = event.read_event()
        warm_linters(hook_event)
        remember_starting_state(hook_event)

        return 0

    stop_checks_on_signal()

    with collecting_notices():
        if phase == "handoff":
            return run_handoff(load_config())

        hook_event = event.read_event()
        settings = Settings(load_config(), weakening.load_rules(), completion.load_response_rules())
        HOOK_PHASES[phase](settings, hook_event)

        notices = new_notices(ReportedOnce("verify-changes", event.session_name(hook_event) + "-notices"))

        if notices:
            event.notify("\n".join(notices))

    return 0
