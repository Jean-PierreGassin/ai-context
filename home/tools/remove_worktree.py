import pathlib
import sys

from changes import git, merge_base, output_of, root_of, try_git


def merged_head(root: str, branch: str) -> str:
    return output_of(
        ["gh", "pr", "view", branch, "--json", "state,headRefOid", "--jq", 'select(.state=="MERGED").headRefOid'], root
    )


def reason_to_keep(root: str, branch: str) -> str:
    head = git(root, "rev-parse", "HEAD").strip()

    if not pathlib.Path(root, ".git").is_file():
        return "it is the main checkout, not a worktree"

    if pathlib.Path.cwd().is_relative_to(root):
        return "the current folder is inside it"

    return reason_to_keep_changes(root, branch, head)


def reason_to_keep_changes(root: str, branch: str, head: str) -> str:
    if git(root, "status", "--porcelain"):
        return "it has uncommitted changes"

    is_pushed = try_git(root, "branch", "--remotes", "--contains", head) or merge_base(root) == head
    is_kept_elsewhere = is_pushed or (branch and merged_head(root, branch) == head)

    return "" if is_kept_elsewhere else "its last commit is on no remote and in no merged PR"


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
