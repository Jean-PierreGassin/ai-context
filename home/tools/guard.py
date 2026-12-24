import sys
import time
from dataclasses import dataclass, field

import approvals
import commit
import deletes
import events
import hook_skips
import leaks
import merges
import pushes
import shell
from changes import root_of


@dataclass
class Earlier:
    branches: dict[str, str] = field(default_factory=dict)
    committed: str = ""
    added: list[commit.Added] = field(default_factory=list)
    has_changed: bool = False
    started: float = field(default_factory=time.monotonic)


def git_refusal(command: shell.Command, command_line: str, earlier: Earlier) -> str:
    directory, subcommand, arguments = approvals.git_parts(command)

    if subcommand == "add":
        earlier.added.append((directory, arguments))
    elif subcommand in ("switch", "checkout"):
        root = root_of(directory)
        earlier.branches[root] = approvals.branch_after(directory, arguments, earlier.branches.get(root, ""))
    elif subcommand == "commit" and earlier.has_changed:
        return "Run git commit as its own command, after the commands that change files, so the commit check sees them."
    elif subcommand == "commit":
        files = commit.files_taken(directory, arguments, earlier.added)
        earlier.committed += leaks.committed_text(directory, command_line, files)

        return commit.refusal(directory, files, earlier.started)

    return ""


def decide(command_line: str, directory: str, session: str = "") -> tuple[str, str]:
    questions: list[str] = []
    made, made_now = deletes.made_in(session), []
    earlier = Earlier()
    is_writing = commit.writes_file(command_line)

    for command in shell.commands(command_line, directory):
        if hook_skips.skips_hooks(command) or hook_skips.script_skips_hooks(command):
            return "deny", "Commit hooks are the gate. Run without skipping them, and ask the user if one is broken."

        branch = earlier.branches.get(root_of(approvals.git_parts(command)[0]), "") if earlier.branches else ""
        merge, merge_reason = merges.decide(command, branch, has_new_commit=bool(earlier.committed))
        unread = approvals.unread_write_pr(command, session)
        refusals = (
            deletes.problem(command, made),
            git_refusal(command, command_line, earlier) if command.name == "git" else "",
            leaks.problem(command, command_line, earlier.committed, branch),
            leaks.harness_detail(command, command_line),
            unread,
            merge_reason if merge == "deny" else "",
            approvals.unassigned_pr(command),
        )

        if refusal := next(filter(None, refusals), ""):
            approvals.remember_write_pr(session) if refusal == unread else None
            return "deny", refusal

        earlier.has_changed |= commit.changes_files(command, is_writing=is_writing)
        questions.append(
            merge_reason
            if merge == "ask"
            else approvals.needs_yes(command) or pushes.question(command, branch, command_line)
        )
        made_now.append(deletes.made_repository(command))

    question = next(filter(None, questions), "")

    if session and not question and any(made_now):
        deletes.remember(session, [*filter(None, made_now)])

    return ("ask", question) if question else ("", "")


def main(agent: str) -> None:
    event = events.read(sys.stdin.read())
    decision, reason = decide(event.command_line, event.directory, event.session)

    if event.is_opening_request:
        decision, reason = "deny", "Use gh or glab, so the final check is read."

    if decision:
        print(event.answer(agent, decision, reason))


if __name__ == "__main__":
    main(sys.argv[1])
