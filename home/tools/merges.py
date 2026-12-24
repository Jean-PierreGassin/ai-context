import json
import re

import records
from changes import output_of, setting, try_git
from github import action_of, plain_words, target_repository, value_of, writes_through_api
from shell import Command

UNPROVEN = (
    "This commit has no passing final check. Run: python3 ~/.agents/tools/final_check.py <evidence folder>"
    " (prove-change says what goes in it)."
)
GREEN = {"SUCCESS", "NEUTRAL", "SKIPPED"}


def opens_pull_request(command: Command) -> bool:
    words = " ".join([command.name, *command.words[1:]])

    if re.match(r"(gh|glab) api ", words):
        creates = re.search(r"/(pulls|merge_requests)/?( |$)|createPullRequest|markPullRequestReady", words)
        return bool(creates) and writes_through_api(command.words)

    return action_of(command) in ("pr create", "pr new") or bool(
        re.match(r"glab mr (create|new)\b|glab mr update\b.* --ready", words)
    )


def opened_commit(command: Command, branch: str) -> str:
    field = re.search(r"\b(?:head|source_branch)=([^\s&]+)", " ".join(command.words))
    options = () if "api" in command.words else ("-H", "--head", "-s", "--source-branch")
    named = field[1] if field else value_of(command.words, *options)

    return try_git(command.directory, "rev-parse", "-q", "--verify", named.rpartition(":")[2] or branch or "HEAD")


def merge_request(command: Command) -> dict | None:
    takes_value = {"-R", "--repo", "-m", "--message", "--squash-message", "--sha"}
    words = command.words[len(("glab", "mr", "merge")) :]
    chosen = [
        word
        for before, word in zip(["", *words], words, strict=False)
        if not word.startswith("-") and before not in takes_value
    ]
    repository = value_of(command.words, "-R", "--repo")
    in_repository = ["-R", repository] if repository else []
    found = output_of(["glab", "mr", "view", *chosen[:1], *in_repository, "--output", "json"], command.directory)

    if not found:
        return None

    request = json.loads(found)
    pipeline = request.get("head_pipeline") or {}
    states = {pipeline["status"].upper()} if pipeline.get("status") else set()

    return {"headRefOid": request["sha"], "states": states, "body": request.get("description")}


def pull_request(command: Command) -> dict | None:
    chosen = plain_words(command)[len(("pr", "merge")) :]
    in_repository = ["-R", target_repository(command)] if chosen else []
    view = ["gh", "pr", "view", *chosen, *in_repository, "--json", "headRefOid,statusCheckRollup,body"]
    found = output_of(view, command.directory)

    if not found:
        return None

    request = json.loads(found)
    checks = [(check.get("conclusion") or check.get("state"), check) for check in request["statusCheckRollup"]]
    waiting = {None, "", "PENDING", "EXPECTED"}
    failed = {check.get("name") or check.get("context") for state, check in checks if state not in GREEN | waiting}
    is_ready = action_of(command) == "pr ready"

    return {
        "headRefOid": request["headRefOid"],
        "states": {state for state, _ in checks},
        "body": request.get("body"),
        "is_ready": is_ready,
        "failed": sorted(failed) if is_ready else [],
    }


def decide(command: Command, branch: str, *, has_new_commit: bool) -> tuple[str, str]:
    action = action_of(command)
    is_full_send = target_repository(command) in {line.lower() for line in setting("full-send")}

    if opens_pull_request(command):
        is_proven = is_full_send or (not has_new_commit and records.passed_level(opened_commit(command, branch)))
        return ("", "") if is_proven else ("deny", UNPROVEN)

    merges_request = (
        command.name == "glab" and command.words[1:2] == ["mr"] and command.words[2:3] in (["merge"], ["accept"])
    )
    undoes = {"--undo", "--disable-auto"} & set(command.words)

    if not merges_request and (action not in ("pr merge", "pr ready") or undoes):
        return "", ""

    request = merge_request(command) if merges_request else pull_request(command)
    is_allowed = target_repository(command) in {line.lower() for line in setting("merge-allowed")}

    return refusal(request, command.directory, is_allowed=is_allowed, is_full_send=is_full_send)


def refusal(request: dict | None, directory: str, *, is_allowed: bool, is_full_send: bool) -> tuple[str, str]:
    if not request:
        return "deny", "It is unreadable. Name it by its number, and check that gh or glab is signed in."

    files = try_git(directory, "ls-tree", "-r", "--full-tree", request["headRefOid"])
    has_ci = not files or re.search(r"\.(github/workflows|circleci|gitlab-ci\.yml)", files)
    proof = records.passed(request["headRefOid"])
    level, why = proof.get("level"), proof.get("reason")
    open_box = re.search(r"^[\s>]*(?:[-*+]|\d+[.)])\s+\[ \]", request["body"] or "", re.MULTILINE)
    reasons = [
        (request["states"] - GREEN and not request.get("is_ready"), "Its checks are not green yet."),
        (not files and not request["states"], "Its head commit is not here. Run it in its clone after `git fetch`."),
        (has_ci and not request["states"], "Its checks do not exist yet. Wait for them."),
        (
            open_box,
            "Its description has open checkboxes. Do and tick each, or replace one with a row that says what stays open.",
        ),
        (not level and not is_full_send, UNPROVEN),
        (
            level and level not in ("L0", "L1") and not why,
            f"Its final check gives no reason for {level}. Rerun it to record one.",
        ),
    ]
    failed = request.get("failed")
    questions = [
        (failed, f"These checks failed: {', '.join(failed or [])}."),
        (not is_full_send and level not in ("L0", "L1"), f"It is {level} because {why}."),
        (not is_full_send and not is_allowed, "Its repository is not in merge-allowed."),
    ]
    refused = next((reason for is_refused, reason in reasons if is_refused), "")
    asked = next((reason for is_asked, reason in questions if is_asked), "")

    return ("deny", refused) if refused else ("ask", asked) if asked else ("", "")
