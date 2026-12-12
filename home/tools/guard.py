import json
import os
import sys
from dataclasses import dataclass, field

import approvals
import commit
import deletes
import hook_skips
import leaks
import merges
import shell
from changes import hook_answer, root_of


@dataclass
class Earlier:
    branches: dict[str, str] = field(default_factory=dict)
    committed: str = ""
    tags: list[str] = field(default_factory=list)
    added: list[commit.Added] = field(default_factory=list)


def git_refusal(command: shell.Command, command_line: str, earlier: Earlier) -> str:
    directory, subcommand, arguments = approvals.git_parts(command)

    if subcommand == "add":
        earlier.added.append((directory, arguments))
    elif subcommand == "tag":
        earlier.tags += [word for word in arguments if not word.startswith("-")]
    elif subcommand in ("switch", "checkout"):
        root = root_of(directory)
        earlier.branches[root] = approvals.branch_after(directory, arguments, earlier.branches.get(root, ""))
    elif subcommand == "commit":
        files = commit.files_taken(directory, arguments, earlier.added)
        earlier.committed += leaks.committed_text(directory, command_line, files)

        return commit.refusal(directory, files)

    return ""


def decide(command_line: str, directory: str) -> tuple[str, str]:
    questions: list[str] = []
    earlier = Earlier()

    for command in shell.commands(command_line, directory):
        if hook_skips.skips_hooks(command):
            return "deny", "Commit hooks are the gate. Run without skipping them, and ask the user if one is broken."

        branch = earlier.branches.get(root_of(approvals.git_parts(command)[0]), "") if earlier.branches else ""
        merge, merge_reason = merges.decide(command, branch, bool(earlier.committed))
        refusals = (
            deletes.problem(command),
            git_refusal(command, command_line, earlier) if command.name == "git" else "",
            leaks.problem(command, command_line, earlier.committed, branch),
            merge_reason if merge == "deny" else "",
        )

        if refusal := next(filter(None, refusals), ""):
            return "deny", refusal

        questions.append(merge_reason if merge == "ask" else approvals.needs_yes(command, branch, earlier.tags))

    question = next(filter(None, questions), "")

    return ("ask", question) if question else ("", "")


def main(agent: str) -> None:
    event = json.load(sys.stdin)
    command_line = event.get("tool_input", {}).get("command") or ""
    decision, reason = decide(command_line, event.get("cwd") or os.getcwd())

    if event["tool_name"].startswith("mcp__"):
        decision, reason = "deny", "Use gh or glab, so the final check is read."

    if not decision:
        return

    if decision == "ask" and agent == "codex":
        decision, reason = "deny", f"{reason} Give the user the exact command to run themselves."

    print(hook_answer(permissionDecision=decision, permissionDecisionReason=reason))


if __name__ == "__main__":
    main(sys.argv[1])
