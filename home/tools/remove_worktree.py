from __future__ import annotations

import pathlib
import subprocess
import sys

from changes import git, merge_base, root_of, try_git


def merged_head(root: str, branch: str) -> str:
    view = ["gh", "pr", "view", branch, "--json", "state,headRefOid", "--jq", 'select(.state=="MERGED").headRefOid']
    found = subprocess.run(view, cwd=root, capture_output=True, text=True, check=False)

    return found.stdout.strip()


def reason_to_keep(root: str, branch: str) -> str:
    head = git(root, "rev-parse", "HEAD").strip()

    if not pathlib.Path(root, ".git").is_file():
        return "it is the main checkout, not a worktree"

    if pathlib.Path.cwd().is_relative_to(root):
        return "the current folder is inside it"

    if git(root, "status", "--porcelain"):
        return "it has uncommitted changes"

    if try_git(root, "branch", "--remotes", "--contains", head) or merge_base(root) == head:
        return ""

    return "" if branch and merged_head(root, branch) == head else "its last commit is on no remote and in no merged PR"


def main(path: str) -> int:
    root = root_of(path)
    branch = try_git(root, "branch", "--show-current")

    if reason := reason_to_keep(root, branch) if root else "it is not a worktree":
        print(f"kept {path}: {reason}")
        return 1

    git_folder = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    main_checkout = str(pathlib.Path(git_folder).parent)
    git(main_checkout, "worktree", "remove", root)

    if branch:
        git(main_checkout, "branch", "-D", branch)

    print(f"removed {root}" + (f" and its branch {branch}" if branch else ""))

    return 0


if __name__ == "__main__":
    sys.exit(max([main(path) for path in sys.argv[1:]], default=2))
