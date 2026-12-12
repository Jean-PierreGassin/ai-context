from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
import time

from changes import STATE


def ask_github(*arguments: str) -> dict | list:
    try:
        found = subprocess.run(["gh", *arguments], capture_output=True, text=True, check=True)
    except FileNotFoundError:
        raise SystemExit("gh is not installed, so this pull request cannot be watched here.") from None
    except subprocess.CalledProcessError as error:
        raise SystemExit(f"gh could not read the pull request: {error.stderr.strip()}") from None

    return json.loads(found.stdout)


def feedback(repo: str, number: str, author: str) -> set[str]:
    sources = (f"issues/{number}/comments", f"pulls/{number}/comments", f"pulls/{number}/reviews")
    pages = [ask_github("api", f"repos/{repo}/{source}?per_page=100", "--paginate") for source in sources]

    return {
        f"feedback from {item['user']['login']}: {item['html_url']} {item.get('updated_at') or item.get('submitted_at')}"
        for item in [item for page in pages for item in page]
        if item["user"]["login"] != author and (item["body"] or item.get("state") == "CHANGES_REQUESTED")
    }


def events(pull_request: dict) -> set[str]:
    passed, waiting = {"SUCCESS", "NEUTRAL", "SKIPPED"}, {None, "", "PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS"}
    short = 7
    head = pull_request["headRefOid"][:short]
    found, states = set(), set()

    if pull_request["state"] != "OPEN":
        return {pull_request["state"].lower()}

    for check in pull_request["statusCheckRollup"]:
        state = check.get("conclusion") or check.get("state")
        states.add(state)

        if state not in passed | waiting:
            name, link = check.get("name") or check.get("context"), check.get("detailsUrl") or check.get("targetUrl")
            found.add(f"check failed on {head}: {name} {link}")

    if pull_request["mergeable"] == "CONFLICTING":
        found.add(f"conflict on {head}")

    if not states - passed:
        found.add(f"{'green' if states else 'no checks'} on {head}")

    return found


def main() -> int:
    parser = argparse.ArgumentParser(description="Wait for the next thing to act on in a pull request, then print it.")
    parser.add_argument("repo", help="owner/name")
    parser.add_argument("number")
    parser.add_argument("--minutes", type=int, default=60)
    options = parser.parse_args()
    memory = STATE / "watched" / f"{options.repo.replace('/', '-')}-{options.number}"
    seen = set(memory.read_text().splitlines()) if memory.is_file() else set()
    fields = "author,state,mergeable,headRefOid,statusCheckRollup"
    poll_seconds = 30
    deadline = datetime.datetime.now() + datetime.timedelta(minutes=options.minutes)

    while datetime.datetime.now() < deadline:
        pull_request = ask_github("pr", "view", options.number, "-R", options.repo, "--json", fields)
        found = events(pull_request) | feedback(options.repo, options.number, pull_request["author"]["login"])

        if new := sorted(found - seen):
            memory.parent.mkdir(parents=True, exist_ok=True)
            memory.write_text("\n".join(sorted(seen | found)))
            print("\n".join(new))
            return 0

        time.sleep(poll_seconds)

    print("nothing new")

    return 1


if __name__ == "__main__":
    sys.exit(main())
