import json
import time

from changes import STATE

RECORDS = STATE / "final-check"


def matching(**wanted: str) -> list[dict]:
    found = [json.loads(path.read_text()) for path in sorted(RECORDS.glob("*.json"))]

    return [record for record in found if all(record[key] == value for key, value in wanted.items())]


def passed_level(commit: str) -> str:
    found = matching(commit=commit)

    return found[-1]["level"] if found and found[-1]["verdict"] == "pass" else ""


def failed_rounds(name: str, branch: str) -> int:
    count = 0

    for record in matching(repository=name, branch=branch):
        count = count + 1 if record["verdict"] == "fail" else 0

    return count


def failed_problems(name: str, branch: str) -> list[str]:
    failed = matching(repository=name, branch=branch, verdict="fail")

    return [f"earlier: {problem}" for record in failed for problem in record.get("problems", [])]


def lost_recipe_lines(name: str, text: str) -> list[str]:
    passed = matching(repository=name, verdict="pass")
    earlier = passed[-1]["recipe"].splitlines() if passed else []

    return [line for line in earlier if line.strip() and line not in text.splitlines()]


def save(record: dict) -> None:
    RECORDS.mkdir(parents=True, exist_ok=True)
    (RECORDS / f"{time.time_ns()}.json").write_text(json.dumps(record, indent=2))
