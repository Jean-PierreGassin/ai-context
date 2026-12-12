import json
import subprocess

import records
from changes import setting
from github import action_of, target_repository
from shell import Command


def is_allowed(command: Command) -> bool:
    return target_repository(command) in {line.lower() for line in setting("merge-allowed")}


def named_pull_request(words: list[str], verb: str) -> list[str]:
    takes_value = [
        "-b",
        "--body",
        "-t",
        "--subject",
        "-F",
        "--body-file",
        "-A",
        "--author-email",
        "--match-head-commit",
    ]
    after_verb = words[words.index(verb) + 1 :]
    pairs = zip(["", *after_verb], after_verb, strict=False)

    return [word for before, word in pairs if not word.startswith("-") and before not in (*takes_value, "-R", "--repo")]


def decide(command: Command) -> tuple[str, str]:
    action = action_of(command)

    if action not in ("pr merge", "pr ready") or "--undo" in command.words:
        return "", ""

    if not is_allowed(command):
        return "ask", "Merging or marking Ready is the user's call in a repository outside merge-allowed."

    chosen = named_pull_request(command.words, action.removeprefix("pr "))
    in_repository = ["-R", target_repository(command)] if chosen else []
    view = ["gh", "pr", "view", *chosen, *in_repository, "--json", "headRefOid,statusCheckRollup"]
    found = subprocess.run(view, cwd=command.directory, capture_output=True, text=True, check=False)

    if found.returncode != 0:
        return "deny", f"The pull request could not be read, so its checks are unknown: {found.stderr.strip()}"

    pull_request = json.loads(found.stdout)
    states = {check.get("conclusion") or check.get("state") for check in pull_request["statusCheckRollup"]}
    level = records.passed_level(pull_request["headRefOid"])

    if states - {"SUCCESS", "NEUTRAL", "SKIPPED"}:
        return "deny", "Its checks are not green yet."

    if not level:
        return "deny", "Its head commit has no passing final check. Run final_check.py on that commit first."

    return ("ask", f"This is an {level} change, so the user decides.") if level in ("L2", "L3") else ("", "")
