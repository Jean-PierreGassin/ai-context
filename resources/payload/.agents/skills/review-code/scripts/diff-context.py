#!/usr/bin/env python3
"""Print base ref, merge-base, diff range, commits, diffstat, missing dependencies and pull request context for code review."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

LOCKFILE_DEPENDENCIES = {
    "composer.lock": ("vendor",),
    "package-lock.json": ("node_modules",),
    "npm-shrinkwrap.json": ("node_modules",),
    "pnpm-lock.yaml": ("node_modules",),
    "yarn.lock": ("node_modules", ".pnp.cjs"),
    "bun.lock": ("node_modules",),
    "bun.lockb": ("node_modules",),
}
PULL_REQUEST_FIELDS = "number,url,state,baseRefName,headRefName,headRefOid,isCrossRepository,author"
NAME_PATTERNS = (
    re.compile(r"\bconst\s+(?:[\w\\?|]+\s+)?([A-Z][A-Z0-9_]*)\s*="),
    re.compile(r"\$(\w+)\s*=(?![=>])"),
    re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*[=:]"),
    re.compile(r"(?:public|protected|private)\s+(?:readonly\s+)?[\w\\?|]+\s+\$(\w+)"),
    re.compile(r"\b(?:function|def|fn)\s+([A-Za-z_]\w*)"),
    re.compile(r"\b(?:class|interface|trait|enum)\s+([A-Z]\w*)"),
    re.compile(r"\b(?:it|test|describe)\(\s*(?:'([^']+)'|\"([^\"]+)\")"),
)
PYTHON_ASSIGNMENT = re.compile(r"^\s*([a-z_][a-z0-9_]*)\s*(?::[^=]+)?=(?!=)")
ADDED_HUNK = re.compile(r"^@@ -\S+ \+(\d+)")
ADDED_PATH_PREFIX = "+++ b/"
PULL_REQUEST_URL = re.compile(r"^https?://(?P<host>[^/]+)/(?P<owner>[^/]+)/(?P<name>[^/]+)/pull/\d+")
NOT_GITHUB_REMOTE = re.compile(r"none of the git remotes .* known GitHub host", re.IGNORECASE)
STACK_LIST_LIMIT = 50
DELETED_AUTHOR = "ghost"
THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line
          comments(first: 100) { pageInfo { hasNextPage } nodes { author { login } body } }
        }
      }
    }
  }
}
"""


class LookupFailed(Exception):
    pass


def git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def detect_base(repo_root: pathlib.Path) -> str:
    for candidate in ("origin/main", "origin/master", "main", "master"):
        if git(repo_root, "rev-parse", "--verify", "--quiet", candidate).returncode == 0:
            return candidate
    raise SystemExit("diff-context: could not detect base branch; pass <base-ref>")


def missing_dependencies(repo_root: pathlib.Path) -> list[str]:
    tracked = [pathlib.PurePosixPath(path) for path in git(repo_root, "ls-files", "-z").stdout.split("\0") if path]
    missing = []

    for lockfile in tracked:
        folders = LOCKFILE_DEPENDENCIES.get(lockfile.name)

        if folders and not any((repo_root / lockfile.parent / folder).exists() for folder in folders):
            missing.append(f"{lockfile.parent / folders[0]}/ is missing for {lockfile}".removeprefix("./"))

    return missing


def context_path(head_sha: str) -> pathlib.Path:
    state_home = os.environ.get("XDG_STATE_HOME", pathlib.Path.home() / ".local" / "state")

    return pathlib.Path(state_home) / "agents" / "review-code" / f"{head_sha}.json"


def gh_json(*arguments: str) -> object:
    completed = subprocess.run(["gh", *arguments], capture_output=True, text=True)

    if completed.returncode != 0:
        raise LookupFailed(f"gh {' '.join(arguments[:2])} failed: {completed.stderr.strip()}")

    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise LookupFailed(f"gh {' '.join(arguments[:2])} returned no JSON: {error}")


def summary(pull_request: dict) -> dict[str, object]:
    return {
        "number": pull_request["number"],
        "url": pull_request["url"],
        "state": pull_request["state"],
        "base": pull_request["baseRefName"],
        "head": pull_request["headRefName"],
        "head_sha": pull_request.get("headRefOid", ""),
        "author": (pull_request.get("author") or {}).get("login", ""),
    }


def names_in(path: str, line: str) -> list[str]:
    patterns = (*NAME_PATTERNS, PYTHON_ASSIGNMENT) if path.endswith(".py") else NAME_PATTERNS
    found = []

    for pattern in patterns:
        for match in pattern.finditer(line):
            name = next(group for group in match.groups() if group)

            if name not in found:
                found.append(name)

    return found


def added_names(repo_root: pathlib.Path, diff_range: str) -> list[str]:
    patch = git(repo_root, "diff", "-U0", "--no-color", "--no-ext-diff", diff_range).stdout
    names, path, line_number = [], None, 0

    for row in patch.splitlines():
        hunk = ADDED_HUNK.match(row)

        if row.startswith("+++ "):
            path = row.removeprefix(ADDED_PATH_PREFIX) if row.startswith(ADDED_PATH_PREFIX) else None
        elif hunk:
            line_number = int(hunk.group(1))
        elif row.startswith("+") and path:
            names += [f"{path}:{line_number} {name}" for name in names_in(path, row[1:])]
            line_number += 1

    return list(dict.fromkeys(names))


def find_pull_request(branch: str, head_sha: str, reference: str | None) -> dict[str, object] | None:
    if reference:
        return summary(gh_json("pr", "view", reference, "--json", PULL_REQUEST_FIELDS))

    if branch == "HEAD":
        return None

    try:
        candidates = gh_json("pr", "list", "--head", branch, "--json", PULL_REQUEST_FIELDS)
    except LookupFailed as error:
        if NOT_GITHUB_REMOTE.search(str(error)):
            return None

        raise

    at_head = [candidate for candidate in candidates if candidate.get("headRefOid") == head_sha]
    same_repository = [candidate for candidate in candidates if not candidate.get("isCrossRepository")]
    matching = at_head or same_repository

    return summary(matching[0]) if matching else None


def repository_of(pull_request: dict[str, object]) -> tuple[str, str, str]:
    parts = PULL_REQUEST_URL.match(str(pull_request["url"]))

    if not parts:
        raise LookupFailed(f"not a pull request URL: {pull_request['url']}")

    return parts["host"], parts["owner"], parts["name"]


def pull_requests_with(repository: str, side: str, branch: str, state: str) -> tuple[list[dict[str, object]], bool]:
    filters = [f"--{side}", branch, "--state", state, "--limit", str(STACK_LIST_LIMIT)]
    listed = gh_json("pr", "list", "--repo", repository, *filters, "--json", PULL_REQUEST_FIELDS)
    neighbours = [item for item in listed if side == "base" or not item.get("isCrossRepository")]

    return [summary(item) for item in neighbours], len(listed) >= STACK_LIST_LIMIT


def current_pull_requests(pull_requests: list[dict[str, object]]) -> list[dict[str, object]]:
    open_pull_requests = [item for item in pull_requests if item["state"] == "OPEN"]

    return open_pull_requests or pull_requests[:1]


def stack_of(pull_request: dict[str, object], repository: str) -> dict[str, list]:
    default_branch = gh_json("repo", "view", repository, "--json", "defaultBranchRef")["defaultBranchRef"]["name"]
    below, limit_reached = [], []
    pending, visited = [pull_request["base"]], {pull_request["head"], default_branch}

    while pending:
        branch = pending.pop()

        if branch in visited:
            continue

        visited.add(branch)
        listed_parents, is_limited = pull_requests_with(repository, "head", branch, "all")
        parents = current_pull_requests(listed_parents)
        below.extend(parents)
        pending.extend(parent["base"] for parent in parents if parent["state"] != "MERGED")
        limit_reached.extend([f"head {branch}"] if is_limited else [])

    above, is_limited = pull_requests_with(repository, "base", str(pull_request["head"]), "open")
    limit_reached.extend([f"base {pull_request['head']}"] if is_limited else [])

    return {"below": below, "above": above, "limit_reached": limit_reached}


def comment_summary(comment: dict) -> dict[str, str]:
    author = comment.get("author") or {"login": DELETED_AUTHOR}

    return {"author": author["login"], "body": comment["body"]}


def thread_summary(node: dict) -> dict[str, object]:
    comments = node["comments"]

    return {
        "id": node["id"],
        "path": node.get("path"),
        "line": node.get("line"),
        "outdated": node.get("isOutdated", False),
        "comments": [comment_summary(comment) for comment in comments["nodes"]],
        "more_comments": comments["pageInfo"]["hasNextPage"],
    }


def unresolved_threads(host: str, owner: str, name: str, number: int) -> list[dict[str, object]]:
    threads, cursor = [], None
    variables = ["-f", f"query={THREADS_QUERY}", "-f", f"owner={owner}", "-f", f"name={name}", "-F", f"number={number}"]

    while True:
        page_variables = ["-f", f"cursor={cursor}"] if cursor else []
        response = gh_json("api", "graphql", "--hostname", host, *variables, *page_variables)
        page = response["data"]["repository"]["pullRequest"]["reviewThreads"]
        threads.extend(thread_summary(node) for node in page["nodes"] if not node["isResolved"])

        if not page["pageInfo"]["hasNextPage"]:
            return threads

        cursor = page["pageInfo"]["endCursor"]


def without_pull_request(branch: str, head_sha: str) -> dict[str, object]:
    return {"head_sha": head_sha, "branch": branch, "pull_request": None, "stack": {"below": [], "above": [], "limit_reached": []}, "threads": []}


def fetch_pull_request_context(branch: str, head_sha: str, reference: str | None) -> dict[str, object]:
    if reference is None and not git(pathlib.Path.cwd(), "remote").stdout.strip():
        return without_pull_request(branch, head_sha)

    if not shutil.which("gh"):
        raise LookupFailed("gh is not installed")

    pull_request = find_pull_request(branch, head_sha, reference)

    if pull_request is None:
        return without_pull_request(branch, head_sha)

    host, owner, name = repository_of(pull_request)
    stack = stack_of(pull_request, f"{host}/{owner}/{name}")
    threads = unresolved_threads(host, owner, name, int(pull_request["number"]))

    return {"head_sha": head_sha, "branch": branch, "pull_request": pull_request, "stack": stack, "threads": threads}


def refresh_pull_request_context(branch: str, head_sha: str, reference: str | None) -> dict[str, object]:
    try:
        context = fetch_pull_request_context(branch, head_sha, reference)
    except (LookupFailed, KeyError, TypeError) as error:
        return {"error": str(error) if isinstance(error, LookupFailed) else f"unexpected gh output: {error!r}"}

    save_context(context, context_path(head_sha))

    return context


def save_context(context: dict[str, object], path: pathlib.Path) -> None:
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.", delete=False) as temporary:
            temporary.write(json.dumps(context, indent=2))

        os.replace(temporary.name, path)


def read_saved_context(path: pathlib.Path) -> dict[str, object]:
    try:
        saved = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}

    return saved if isinstance(saved, dict) else {}


def describes(saved: dict[str, object], branch: str, reference: str | None) -> bool:
    if reference is None:
        return saved.get("branch") == branch

    pull_request = saved.get("pull_request") or {}

    return reference in (str(pull_request.get("number")), pull_request.get("url"))


def pull_request_context(branch: str, head_sha: str, reference: str | None) -> dict[str, object]:
    saved = read_saved_context(context_path(head_sha))

    if saved and describes(saved, branch, reference):
        return saved

    return refresh_pull_request_context(branch, head_sha, reference)


def print_pull_request_context(context: dict[str, object], head_sha: str) -> None:
    if "error" in context:
        print(f"Pull request: lookup failed: {context['error']}")
        return

    pull_request = context["pull_request"]

    if pull_request is None:
        print("Pull request: none for this branch")
        return

    print(f"Pull request: #{pull_request['number']} {pull_request['url']} ({pull_request['head']} into {pull_request['base']})")

    if pull_request["head_sha"] != head_sha:
        print(f"  Its head {pull_request['head_sha']} is not this checkout's HEAD {head_sha}")

    for side in ("below", "above"):
        if context["stack"][side]:
            print(f"Stack {side}:")

        for item in context["stack"][side]:
            print(f"  #{item['number']} {item['state'].lower()} {item['head']} into {item['base']} {item['url']}")

    if context["stack"]["limit_reached"]:
        print(f"Stack lookup reached the {STACK_LIST_LIMIT} pull request limit for: {', '.join(context['stack']['limit_reached'])}")

    print(f"Unresolved review threads: {len(context['threads'])}")

    for thread in context["threads"]:
        print(f"  {thread['id']} {thread['path']}:{thread['line']}{' (outdated)' if thread['outdated'] else ''}")

        if thread["more_comments"]:
            print("    Only the first 100 comments are listed: open the thread for the rest")

        for comment in thread["comments"]:
            first_line, *more_lines = comment["body"].strip().splitlines() or [""]
            print(f"    {comment['author']}: {first_line}")

            for line in more_lines:
                print(f"      {line}".rstrip())


def print_names_and_save(context: dict[str, object], names: list[str], head_sha: str) -> None:
    if names:
        print("Names added:")

    for name in names:
        print(f"  {name}")

    if "error" in context:
        return

    save_context({**context, "names": names}, context_path(head_sha))
    print(f"Context: {context_path(head_sha)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the review range and its pull request context.")
    parser.add_argument("base", nargs="?", help="Base ref (defaults to the detected trunk)")
    parser.add_argument("--pr", help="Pull request number or URL (defaults to the open pull request for this branch)")
    arguments = parser.parse_args(argv)

    repo_root = pathlib.Path(
        subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()
    )
    base = arguments.base or detect_base(repo_root)
    head_branch = git(repo_root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    head_sha = git(repo_root, "rev-parse", "HEAD").stdout.strip()
    merge_base = git(repo_root, "merge-base", base, "HEAD").stdout.strip()
    diff_range = f"{base}...HEAD"

    print(f"Branch: {head_branch}")
    print(f"Base: {base}")
    print(f"Merge-base: {merge_base}")
    print(f"Range: {diff_range}")

    commits = git(repo_root, "log", "--oneline", diff_range).stdout.strip()
    if commits:
        print("Commits:")
        for line in commits.splitlines():
            print(f"  {line}")

    stat = git(repo_root, "diff", "--stat", diff_range).stdout.strip()
    if stat:
        print("Diffstat:")
        for line in stat.splitlines():
            print(f"  {line}")

    wt_status = git(repo_root, "status", "--short").stdout.strip()
    if wt_status:
        print("Uncommitted:")
        for line in wt_status.splitlines():
            print(f"  {line}")

    missing = missing_dependencies(repo_root)
    if missing:
        print("Missing dependencies:")
        for line in missing:
            print(f"  {line}")

    context = refresh_pull_request_context(head_branch, head_sha, arguments.pr)
    print_pull_request_context(context, head_sha)
    print_names_and_save(context, added_names(repo_root, diff_range), head_sha)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
