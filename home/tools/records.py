import collections
import json
import time

from changes import STATE

RECORDS = STATE / "final-check"


def matching(**wanted: str) -> list[dict]:
    found = [json.loads(path.read_text()) for path in sorted(RECORDS.glob("*.json"))]

    return [record for record in found if all(record[key] == value for key, value in wanted.items())]


def passed(commit: str) -> dict:
    found = matching(commit=commit)

    return found[-1] if found and found[-1]["verdict"] == "pass" else {}


def passed_level(commit: str) -> str:
    return passed(commit).get("level", "")


def failed_review(name: str, branch: str) -> dict:
    found = [record for record in matching(repository=name, branch=branch) if "findings" in record]

    return found[-1] if found and found[-1]["verdict"] == "fail" else {}


def still_open(name: str, branch: str) -> list[dict]:
    found = matching(repository=name, branch=branch)
    last = found[-1] if found else {}

    return [old for old in last.get("earlier", []) if old["fate"] == "open"] if last.get("verdict") == "fail" else []


def summary() -> str:
    branches: dict[tuple[str, str], list[str]] = {}

    for record in matching():
        if record["verdict"] in ("pass", "fail"):
            branches.setdefault((record["repository"], record["branch"]), []).append(record["verdict"])

    first = sum(verdicts[0] == "pass" for verdicts in branches.values())
    fates = collections.Counter(
        old["fate"] for record in matching() for old in record.get("earlier", []) if old["fate"] != "open"
    )
    kinds = collections.Counter(
        f"{found['severity']} {found['status']}"
        for record in matching()
        for found in record.get("findings", [])
        if "fate" not in found
    )
    counts = [f"{count} {kind}" for kind, count in [*kinds.most_common(), *fates.most_common()]]
    total = sum(map(len, branches.values()))

    return "\n".join([f"{len(branches)} changes, {first} passed in round one, {total} reviews", *counts])


def lost_recipe_lines(name: str, text: str) -> list[str]:
    passed = matching(repository=name, verdict="pass")
    earlier = passed[-1]["recipe"].splitlines() if passed else []

    return [line for line in earlier if line.strip() and line not in text.splitlines()]


def save(record: dict) -> None:
    RECORDS.mkdir(parents=True, exist_ok=True)
    (RECORDS / f"{time.time_ns()}.json").write_text(json.dumps(record, indent=2))


if __name__ == "__main__":
    print(summary())
