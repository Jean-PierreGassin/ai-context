#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

SETTINGS_FORMAT = (
    "<owner/repo> <provider> approve=<job> [never=<job>...], or <owner/repo> auto for a repository that deploys on merge, "
    "or <owner/repo> tag for one that releases with a version tag"
)
SUPPORTED_PROVIDER = "circleci"
DEPLOYS_ON_MERGE = "auto"
NO_RELEASE_STEP = {DEPLOYS_ON_MERGE: "deploys on merge", "tag": "releases with a version tag"}
ON_DEFAULT_BRANCH = {"identical", "behind"}
SHORT_SHA_LENGTH = 7
COMMIT = re.compile(r"[0-9a-fA-F]{7,40}")
INTERVAL_SECONDS = 15
TIMEOUT_SECONDS = 3600
REFUSED = 1


class Refusal(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    repository: str
    provider: str
    approve: str
    never: frozenset[str]


@dataclass(frozen=True)
class Job:
    id: str
    name: str
    kind: str
    status: str
    dependencies: tuple[str, ...]
    approval_id: str


@dataclass(frozen=True)
class Workflow:
    id: str
    created_at: str
    branch: str
    revision: str


def settings_path() -> pathlib.Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or str(pathlib.Path.home() / ".config")

    return pathlib.Path(config_home) / "agents" / "release"


def parse_settings_line(path: pathlib.Path, fields: list[str]) -> Settings:
    kind = fields[1].lower()

    if kind in NO_RELEASE_STEP:
        if fields[2:]:
            raise Refusal(f"The line for {fields[0]} in {path} takes no options with {kind}: {SETTINGS_FORMAT}.")

        return Settings(fields[0], kind, "", frozenset())

    options = [field.partition("=") for field in fields[2:]]
    approve = [value for name, _, value in options if name == "approve" and value]
    never = frozenset(value for name, _, value in options if name == "never" and value)
    unknown = [name + separator + value for name, separator, value in options if name not in ("approve", "never") or not value]

    if len(approve) != 1 or unknown:
        raise Refusal(f"The line for {fields[0]} in {path} needs exactly one approve=<job>: {SETTINGS_FORMAT}.")

    if approve[0] in never:
        raise Refusal(f"{approve[0]} is listed under never= for {fields[0]} in {path}, so it is never approved.")

    return Settings(fields[0], fields[1].lower(), approve[0], never)


def find_settings(repository: str) -> Settings | None:
    path = settings_path()
    lines = path.read_text().splitlines() if path.is_file() else []

    for line in lines:
        fields = line.partition("#")[0].split()

        if fields and fields[0].lower() == repository.lower():
            return parse_settings_line(path, fields if len(fields) > 1 else [*fields, ""])

    return None


def read_settings(repository: str) -> Settings:
    settings = find_settings(repository)

    if settings is None:
        raise Refusal(f"No release line for {repository} in {settings_path()}. Add one: {SETTINGS_FORMAT}.")

    return settings


def check_commit(commit: str) -> None:
    if not COMMIT.fullmatch(commit):
        raise Refusal(f"{commit} is not a commit SHA of 7 to 40 hex characters.")


def release_question(repository: str, commit: str, change: str = "") -> str:
    return f"Release {repository}{' ' + change if change else ''} at {commit[:SHORT_SHA_LENGTH]} to production?"


def gh(endpoint: str, *arguments: str) -> str:
    result = subprocess.run(["gh", "api", endpoint, *arguments], capture_output=True, text=True)

    if result.returncode != 0:
        raise Refusal(f"gh api {endpoint} failed: {(result.stderr or result.stdout).strip()}")

    return result.stdout


def merged_commit(repository: str, commit: str) -> tuple[str, str]:
    default_branch = gh(f"repos/{repository}", "--jq", ".default_branch").strip()
    sha = gh(f"repos/{repository}/commits/{commit}", "--jq", ".sha").strip()
    status = gh(f"repos/{repository}/compare/{default_branch}...{sha}", "--jq", ".status").strip()

    if status not in ON_DEFAULT_BRANCH:
        raise Refusal(f"{sha[:SHORT_SHA_LENGTH]} is not on {default_branch}, {repository}'s default branch ({status}). Release only merged commits.")

    return sha, default_branch


def commit_reports(repository: str, sha: str) -> list[str]:
    statuses = gh(f"repos/{repository}/commits/{sha}/statuses", "--paginate", "--jq", ".[].target_url // empty")
    check_runs = gh(f"repos/{repository}/commits/{sha}/check-runs", "--paginate", "--jq", ".check_runs[] | (.details_url // empty), (.external_id // empty)")

    return (statuses + check_runs).splitlines()


class CircleCI:
    label = "CircleCI"
    WORKFLOW = re.compile(r"(?:circleci\.com/(?:[^\s?#]*/)?(?:workflows?|workflow-run)/|\"workflow-id\"\s*:\s*\")([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.IGNORECASE)
    FINISHED = frozenset({"success", "failed", "not_run", "canceled", "infrastructure_fail", "timedout", "terminated-unknown", "unauthorized"})

    def api(self, path: str, *arguments: str) -> Any:
        environment = {name: value for name, value in os.environ.items() if not (name.startswith("CIRCLE") and "TOKEN" in name)}
        result = subprocess.run(["circleci", "api", path, *arguments], capture_output=True, text=True, env=environment)

        if result.returncode != 0:
            raise Refusal(f"circleci api {path} failed; sign in with `circleci auth login` if it is not: {(result.stderr or result.stdout).strip()}")

        return json.loads(result.stdout or "null")

    def workflows(self, reports: Iterable[str]) -> list[str]:
        found = [match.group(1).lower() for report in reports for match in self.WORKFLOW.finditer(report)]

        return list(dict.fromkeys(found))

    def workflow(self, workflow_id: str) -> Workflow:
        details = self.api(f"api/v2/workflow/{workflow_id}")
        pipeline = self.api(f"api/v2/pipeline/{details.get('pipeline_id', '')}")
        vcs = pipeline.get("vcs") or {}

        return Workflow(workflow_id, str(details.get("created_at", "")), str(vcs.get("branch", "")), str(vcs.get("revision", "")))

    def jobs(self, workflow: str) -> list[Job]:
        items: list[dict[str, Any]] = []
        page_token = ""

        while True:
            response = self.api(f"api/v2/workflow/{workflow}/job" + (f"?page-token={page_token}" if page_token else ""))
            items += response.get("items", [])
            page_token = response.get("next_page_token") or ""

            if not page_token:
                break

        return [
            Job(str(item["id"]), str(item["name"]), str(item.get("type", "")), str(item.get("status", "")), tuple(item.get("dependencies") or ()), str(item.get("approval_request_id") or item["id"]))
            for item in items
        ]

    def approve(self, workflow: str, job: Job) -> None:
        self.api(f"api/v2/workflow/{workflow}/approve/{job.approval_id}", "-X", "POST")

    def is_finished(self, job: Job) -> bool:
        return job.status in self.FINISHED


def provider_for(settings: Settings) -> CircleCI:
    if settings.provider != SUPPORTED_PROVIDER:
        raise Refusal(f"{settings.provider} is not a supported provider for {settings.repository}; supported: {SUPPORTED_PROVIDER}.")

    return CircleCI()


def approval_job(provider: CircleCI, workflows: list[Workflow], settings: Settings, question: str) -> tuple[str, Job]:
    named = [(workflow, job) for workflow in workflows for job in provider.jobs(workflow.id) if job.name == settings.approve and job.kind == "approval"]
    approved = [(workflow, job) for workflow, job in named if job.status == "success"]

    if not named:
        raise Refusal(f"No approval job named {settings.approve} in {provider.label} workflow {', '.join(workflow.id for workflow in workflows)}.")

    if approved:
        workflow, job = max(approved, key=lambda pair: pair[0].created_at)
        return workflow.id, job

    newest = max(workflow.created_at for workflow, _ in named)
    latest = [(workflow, job) for workflow, job in named if workflow.created_at == newest]

    if len(latest) > 1:
        raise Refusal(f"{settings.approve} is in more than one newest workflow ({', '.join(workflow.id for workflow, _ in latest)}); approve none of them.")

    workflow, job = latest[0]

    if job.status != "on_hold":
        raise Refusal(
            f"{settings.approve} is {job.status}, not on hold, in workflow {workflow.id}, the newest for this commit. "
            f"The user's yes is used up. Once it is on hold, ask the user again with exactly: {question}"
        )

    return workflow.id, job


def downstream(jobs: list[Job], root: Job) -> list[Job]:
    reached = {root.id, root.approval_id}
    found: list[Job] = []
    changed = True

    while changed:
        changed = False

        for job in jobs:
            if job.id not in reached and reached & set(job.dependencies):
                reached.add(job.id)
                found.append(job)
                changed = True

    return [job for job in jobs if job in found]


def held_elsewhere(jobs: list[Job], job: Job, root: Job) -> bool:
    by_id = {candidate.id: candidate for candidate in jobs}
    pending = list(job.dependencies)
    seen: set[str] = set()

    while pending:
        upstream = by_id.get(pending.pop())

        if upstream is None or upstream.id in seen or upstream.id == root.id:
            continue

        seen.add(upstream.id)

        if upstream.kind == "approval" and upstream.status == "on_hold":
            return True

        pending += upstream.dependencies

    return False


def follow(provider: CircleCI, workflow: str, root: Job, interval: float, timeout: float, title: str) -> int:
    started = time.monotonic()
    reported: dict[str, str] = {}

    while True:
        jobs = provider.jobs(workflow)
        deploys = downstream(jobs, root)

        for job in deploys:
            if reported.get(job.id) != job.status:
                reported[job.id] = job.status
                print(f"{job.name}: {job.status}", flush=True)

        waiting = [job for job in deploys if job.status == "on_hold" or held_elsewhere(jobs, job, root)]
        settled = [job for job in deploys if provider.is_finished(job) or job in waiting]

        if len(settled) == len(deploys):
            return result(deploys, waiting, title)

        if time.monotonic() - started >= timeout:
            running = [f"{job.name} {job.status}" for job in deploys if job not in settled]
            print(f"Stopped following {title} after {round(timeout)}s; still running: {', '.join(running)}.")
            return REFUSED

        time.sleep(interval)


def result(deploys: list[Job], waiting: list[Job], title: str) -> int:
    if not deploys:
        print(f"Released {title}: no jobs depend on the approval.")
        return 0

    failed = [f"{job.name} {job.status}" for job in deploys if job.status != "success" and job not in waiting]

    if failed:
        print(f"Release of {title} failed: {', '.join(failed)}.")
        return REFUSED

    if waiting:
        print(f"Release of {title} waits on another approval: {', '.join(f'{job.name} {job.status}' for job in waiting)}.")
        return REFUSED

    print(f"Released {title}: {', '.join(job.name for job in deploys)} succeeded.")
    return 0


def release(repository: str, commit: str) -> int:
    check_commit(commit)
    settings = read_settings(repository)

    if settings.provider in NO_RELEASE_STEP:
        raise Refusal(f"{repository} {NO_RELEASE_STEP[settings.provider]}, so there is nothing to release.")

    provider = provider_for(settings)
    sha, default_branch = merged_commit(repository, commit)
    short = sha[:SHORT_SHA_LENGTH]
    reported = provider.workflows(commit_reports(repository, sha))
    workflows = [workflow for workflow in map(provider.workflow, reported) if workflow.branch == default_branch and workflow.revision == sha]

    if not workflows:
        raise Refusal(f"No {provider.label} workflow reported on {short} in its commit statuses or check runs ran on {default_branch}.")

    workflow, job = approval_job(provider, workflows, settings, release_question(repository, sha))
    print(f"{repository} {short} is on {default_branch}; {provider.label} workflow {workflow}.", flush=True)

    if job.status == "success":
        print(f"{job.name}: already approved", flush=True)
    else:
        provider.approve(workflow, job)
        print(f"{job.name}: approved", flush=True)

    return follow(provider, workflow, job, INTERVAL_SECONDS, TIMEOUT_SECONDS, f"{repository} {short}")


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="release.py", description="Approve the production release hold for a merged commit, then follow its deploy jobs.", allow_abbrev=False)
    parser.add_argument("repository", help="owner/repo")
    parser.add_argument("commit", help="the merge commit on the default branch, 7 to 40 hex characters")
    options = parser.parse_args(arguments)

    try:
        return release(options.repository, options.commit)
    except Refusal as refusal:
        print(f"Refused: {refusal}", file=sys.stderr)
        return REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
