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


def decide(command: Command, branch: str, has_new_commit: bool) -> tuple[str, str]:
    action = action_of(command)

    if opens_pull_request(command):
        is_proven = not has_new_commit and records.passed_level(opened_commit(command, branch))
        return ("", "") if is_proven else ("deny", UNPROVEN)

    if command.name == "glab" and " mr merge" in " ".join(command.words):
        return "ask", "Merging is the user's call. Its checks were not read."

    if action not in ("pr merge", "pr ready") or "--undo" in command.words:
        return "", ""

    chosen = plain_words(command)[len(("pr", "merge")) :]
    in_repository = ["-R", target_repository(command)] if chosen else []
    view = ["gh", "pr", "view", *chosen, *in_repository, "--json", "headRefOid,statusCheckRollup,body"]
    found = output_of(view, command.directory)

    if not found:
        return "deny", "It is unreadable. Name it by its number, check `gh auth`."

    pull_request = json.loads(found)
    states = {check.get("conclusion") or check.get("state") for check in pull_request["statusCheckRollup"]}
    level = records.passed_level(pull_request["headRefOid"])
    is_allowed = target_repository(command) in {line.lower() for line in setting("merge-allowed")}
    is_green = not states - {"SUCCESS", "NEUTRAL", "SKIPPED"}

    if is_allowed and not is_green:
        return "deny", "Its checks are not green yet."

    if is_allowed and re.search(r"^[\s>]*(?:[-*+]|\d+[.)])\s+\[ \]", pull_request.get("body") or "", re.MULTILINE):
        return (
            "deny",
            "Its description has open checkboxes. Do and tick each, or replace one with a row that says what stays open.",
        )

    if not level and (is_allowed or action == "pr ready"):
        return "deny", UNPROVEN

    files = try_git(command.directory, "ls-tree", "-r", "--full-tree", pull_request["headRefOid"])
    no_ci = files and not re.search(r"\.(github/workflows|circleci)/", files)

    if is_allowed and (states or no_ci) and level in ("L0", "L1"):
        return "", ""

    proof = f"passed the final check as {level}" if level else "has no passing final check"
    checks = ("are green" if is_green else "are not green") if states else "do not exist"

    return "ask", f"Merging or marking Ready is the user's call here. This commit {proof}, and its checks {checks}."
