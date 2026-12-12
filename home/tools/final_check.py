from __future__ import annotations

import argparse
import pathlib
import sys

import evidence
import recipe
import records
import reviewer
import risk
import style
from changes import changed_files, merge_base, repository, root_of, try_git

MAXIMUM_ROUNDS = 3


def report(verdict: str, problems: list[str]) -> int:
    most = 30
    shown = [f"- {problem}" for problem in problems[:most]]
    hidden = [f"and {len(problems) - most} more"] if len(problems) > most else []
    print("\n".join([f"final check: {verdict}", *shown, *hidden]))

    return 0 if verdict == "pass" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Have one fresh reviewer judge a committed change by its evidence.")
    parser.add_argument("evidence", type=pathlib.Path, help="folder with goal.md, run.txt and what the change needs")
    parser.add_argument("repo", nargs="?", default=".")
    parser.add_argument("base", nargs="?", default="")
    parser.add_argument(
        "--after-person", action="store_true", help="the user decided to go on after three failed rounds"
    )
    options = parser.parse_args()
    root, folder = root_of(options.repo), options.evidence.resolve()
    name, branch = repository(root), try_git(root, "branch", "--show-current")
    commit, base = try_git(root, "rev-parse", "HEAD"), merge_base(root, options.base)
    record = {"repository": name, "branch": branch, "commit": commit, "recipe": recipe.read(root)}
    record["level"] = risk.level_of(root, base)

    if options.after_person:
        records.save({**record, "verdict": "reopened"})

    if records.failed_rounds(name, branch) >= MAXIMUM_ROUNDS:
        return report(
            "stopped",
            [f"{MAXIMUM_ROUNDS} rounds failed. Show the user the problems. If they say go on, add --after-person."],
        )

    if try_git(root, "status", "--porcelain"):
        return report("not run", ["Commit everything first: the result belongs to one exact commit."])

    if findings := style.on_branch(root, base):
        return report("not run", findings)

    committed_at = int(try_git(root, "log", "-1", "--format=%ct"))

    if missing := evidence.missing(folder, changed_files(root, base), record["recipe"], committed_at):
        return report("not run", missing)

    lost, kept = records.lost_recipe_lines(name, record["recipe"]), style.kept(root)
    verdict, problems = reviewer.review(root, base, folder, lost, kept)
    records.save({**record, "verdict": verdict, "problems": problems})

    return report(verdict, problems)


if __name__ == "__main__":
    sys.exit(main())
