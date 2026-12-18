import re
import sys
from dataclasses import dataclass, field

import approvals
import commit
import deletes
import events
import hook_skips
import leaks
import merges
import shell
from changes import root_of
from quoting import hide_literals


@dataclass
class Earlier:
    branches: dict[str, str] = field(default_factory=dict)
    committed: str = ""
    tags: list[str] = field(default_factory=list)
    added: list[commit.Added] = field(default_factory=list)
    changed: bool = False


def git_refusal(command: shell.Command, command_line: str, earlier: Earlier) -> str:
    directory, subcommand, arguments = approvals.git_parts(command)

    if subcommand == "add":
        earlier.added.append((directory, arguments))
    elif subcommand == "tag":
        earlier.tags += [word for word in arguments if not word.startswith("-")]
    elif subcommand in ("switch", "checkout"):
        root = root_of(directory)
        earlier.branches[root] = approvals.branch_after(directory, arguments, earlier.branches.get(root, ""))
    elif subcommand == "commit" and earlier.changed:
        return "Run git commit as its own command, after the commands that change files, so the commit check sees them."
    elif subcommand == "commit":
        files = commit.files_taken(directory, arguments, earlier.added)
        earlier.committed += leaks.committed_text(directory, command_line, files)

        return commit.refusal(directory, files)

    return ""


def edits_allow_list(command: shell.Command, command_line: str, writes: bool) -> str:
    redirects = re.findall(r">+\s*(\S+)", hide_literals(command_line))
    named = any("style-allowed" in word for word in [*command.words, *redirects])
    named = named and commit.changes_files(command, writes)

    return "Only the user keeps a style finding: run style.py allow, which asks them." if named else ""


def decide(command_line: str, directory: str) -> tuple[str, str]:
    questions: list[str] = []
    earlier = Earlier()
    writes = commit.writes_file(command_line)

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
            edits_allow_list(command, command_line, writes),
        )

        if refusal := next(filter(None, refusals), ""):
            return "deny", refusal

        earlier.changed |= commit.changes_files(command, writes)
        questions.append(merge_reason if merge == "ask" else approvals.needs_yes(command, branch, earlier.tags))

    question = next(filter(None, questions), "")

    return ("ask", question) if question else ("", "")


def main(agent: str) -> None:
    event = events.read(sys.stdin.read())
    decision, reason = decide(event.command_line, event.directory)

    if event.opens_request:
        decision, reason = "deny", "Use gh or glab, so the final check is read."

    if decision:
        print(event.answer(agent, decision, reason))


if __name__ == "__main__":
    main(sys.argv[1])
