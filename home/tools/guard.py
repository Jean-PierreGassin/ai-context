from __future__ import annotations

import json
import os
import re
import sys

import approvals
import commit
import deletes
import leaks
import merges
import shell


def commit_problem(command: shell.Command, added: list[list[str]]) -> str:
    directory, subcommand, arguments = approvals.git_parts(command) if command.name == "git" else ("", "", [])

    if subcommand == "add":
        added.append(arguments)

    if subcommand != "commit" or not os.path.isdir(directory):
        return ""

    stages_all = any(re.match(r"-[a-z]*a|--all", word) for word in arguments)
    found = commit.problems(directory, added, stages_all)
    keep = "Fix each, or keep one by adding `<id> <reason>` to the file `git rev-parse --git-path agents-kept` names."

    return "\n".join([keep, *found]) if found else ""


def decide(command_line: str, directory: str) -> tuple[str, str]:
    questions: list[str] = []
    added: list[list[str]] = []

    for command in shell.commands(command_line, directory):
        if approvals.skips_hooks(command):
            return (
                "deny",
                "Commit hooks are the gate. Run without skipping them; if one fails for another reason, ask the user.",
            )

        merge, merge_reason = merges.decide(command)
        refusals = (
            deletes.problem(command),
            merge_reason if merge == "deny" else "",
            leaks.problem(command, command_line),
            commit_problem(command, added),
        )

        if refusal := next(filter(None, refusals), ""):
            return "deny", refusal

        questions += [merge_reason if merge == "ask" else "", approvals.needs_yes(command)]

    question = next(filter(None, questions), "")

    return ("ask", question) if question else ("", "")


def main(agent: str) -> None:
    event = json.load(sys.stdin)
    command_line = event.get("tool_input", {}).get("command") or ""
    decision, reason = decide(command_line, event.get("cwd") or os.getcwd())

    if not decision:
        return

    if decision == "ask" and agent == "codex":
        decision, reason = "deny", f"{reason} Give the user the exact command to run themselves."

    output = {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "claude")
