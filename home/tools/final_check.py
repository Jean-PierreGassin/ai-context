import argparse
import pathlib
import shutil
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
    hidden = [f"and {len(problems) - most} more"] if len(problems) > most else []
    print("\n".join([f"final check: {verdict}", *(f"- {problem}" for problem in problems[:most]), *hidden]))

    return 0 if verdict == "pass" else 1


def describe(found: dict) -> str:
    sort = found["severity"].replace("_", " ") if found["status"] == "confirmed" else found["status"]
    proof = f" Shown by: {found['proof']}" if found["proof"] else ""

    return f"{sort}: {found['place']}: {found['problem']}{proof}"


def judge(root: str, folder: pathlib.Path, record: dict, base: str, last: dict) -> int:
    lost = "\n".join(records.lost_recipe_lines(record["repository"], record["recipe"]))
    kept = "\n".join(f"{key} {reason}" for key, reason in style.allowed(root).items())
    facts = [
        f"Base commit: {base}\nDiff: git diff {base}...HEAD",
        f"Recipe lines removed since the last passed check:\n{lost}" if lost else "",
        f"Style findings the user allowed:\n{kept}" if kept else "",
    ]

    if not reviewer.is_briefed(folder, record["commit"], last):
        return report("review needed", reviewer.brief(root, folder, facts, last, record["commit"]))

    answer = reviewer.read(folder, last)

    if "missing" in answer:
        return report("not run", answer["missing"])

    answer["findings"].sort(key=reviewer.is_blocking, reverse=True)
    verdict = "fail" if any(map(reviewer.is_blocking, answer["findings"])) else "pass"
    records.save({**record, **answer, "verdict": verdict, "goal": (folder / "goal.md").read_text()})
    shutil.rmtree(folder / "review")

    return report(verdict, [describe(found) for found in answer["findings"] if found["status"] != "wrong"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Brief the reviewers of a commit, then judge their answers.")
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

    last = records.failed_review(name, branch)

    if records.failed_rounds(name, branch) > 1:
        still_open = [describe(found) for found in last.get("findings", []) if reviewer.is_blocking(found)]
        return report("stopped", ["Two fails. Show the user what is open. On a yes, add --after-person.", *still_open])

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

    return judge(root, folder, record, base, last)


if __name__ == "__main__":
    sys.exit(main())
