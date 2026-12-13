import argparse
import pathlib
import sys

import evidence
import recipe
import record as recording
import records
import removed
import reviewer
import risk
import style
from changes import changed_files, merge_base, repository, root_of, try_git


def report(verdict: str, problems: list[str]) -> int:
    most = 30
    shown = [f"- {problem}" for problem in problems[:most]]
    hidden = [f"and {len(problems) - most} more"] if len(problems) > most else []
    print("\n".join([f"final check: {verdict}", *shown, *hidden]))

    return 0 if verdict == "pass" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Have a reviewer judge a commit.")
    parser.add_argument("evidence", type=pathlib.Path)
    parser.add_argument("repo", nargs="?", default=".")
    parser.add_argument("base", nargs="?", default="")
    parser.add_argument("--after-person", action="store_true", help="the user said to go on")
    options = parser.parse_args()
    root, folder = root_of(options.repo), options.evidence.resolve()
    name, branch = repository(root), try_git(root, "branch", "--show-current")
    commit, base = try_git(root, "rev-parse", "HEAD"), merge_base(root, options.base)
    record = {"repository": name, "branch": branch, "commit": commit, "recipe": recipe.read(root)}
    record["level"] = risk.level_of(root, base)

    if options.after_person:
        records.save({**record, "verdict": "reopened"})

    if records.failed_rounds(name, branch) > 2:
        return report("stopped", ["Three fails. Ask the user. On a yes, add --after-person."])

    if try_git(root, "status", "--porcelain"):
        return report("not run", ["Commit everything first: the result belongs to one exact commit."])

    if findings := style.on_branch(root, base):
        return report("not run", findings)

    committed_at = int(try_git(root, "log", "-1", "--format=%ct"))
    missing = evidence.missing(folder, changed_files(root, base), record["recipe"], committed_at)
    missing += recording.problems(folder / "run.txt", commit)
    goal = (folder / "goal.md").read_text() if (folder / "goal.md").is_file() else ""

    if missing := missing + removed.without_reason(root, base, recipe.globs(record["recipe"], "rule"), goal):
        return report("not run", missing)

    lost, kept = records.lost_recipe_lines(name, record["recipe"]), style.kept(root)
    answer = reviewer.review(root, base, folder, lost, kept)
    earlier = records.failed_problems(name, branch) if answer["verdict"] == "fail" else []
    records.save({**record, **{key: answer[key] for key in ("verdict", "changes_data", "problems")}})
    again = [
        "Failed before on this branch. If a problem is of the same kind, change the approach, do not patch it again:"
    ]
    notes = [f"unsure: {note}" for note in answer["unsure"]]

    return report(answer["verdict"], [*answer["problems"], *notes, *(again + earlier if earlier else [])])


if __name__ == "__main__":
    sys.exit(main())
