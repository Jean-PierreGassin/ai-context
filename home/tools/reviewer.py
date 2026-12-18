import json
import pathlib
import re
import shutil

import headless

TOOLS = pathlib.Path(__file__).parent
TEXT = {"type": "string"}
MISSING = "It changes data or a calculation: add old/, new/ and input.txt from one real input."


def choice(*options: str) -> dict:
    return {"type": "string", "enum": [*options]}


def listed(**properties: dict) -> dict:
    return {"type": "array", "items": headless.strict_object(properties)}


FOUND = headless.strict_object(
    {"findings": listed(place=TEXT, problem=TEXT, how_to_show=TEXT), "changes_data": {"type": "boolean"}}
)
JUDGED = headless.strict_object(
    {
        "findings": listed(
            place=TEXT,
            problem=TEXT,
            status=choice("confirmed", "unproven", "wrong"),
            severity=choice("important", "nit", "already_there"),
            proof=TEXT,
        ),
        "earlier": listed(number={"type": "integer"}, fate=choice("fixed", "open", "wrong")),
        "changes_data": {"type": "boolean"},
    }
)


def angles() -> dict[str, str]:
    start, *parts = re.split(r"^## (?=\w+$)", (TOOLS / "review_find.md").read_text(), flags=re.MULTILINE)

    return {part.partition("\n")[0]: start + part for part in parts}


def stamp(commit: str, last: dict) -> dict:
    return {"commit": commit, "earlier": last.get("commit", "")}


def is_briefed(folder: pathlib.Path, commit: str, last: dict) -> bool:
    brief = folder / "review" / "brief.json"

    return brief.is_file() and json.loads(brief.read_text()) == stamp(commit, last)


def blocking_before(last: dict) -> list[dict]:
    return [old for old in last["findings"] if is_blocking(old)]


def brief(root: str, folder: pathlib.Path, facts: list[str], last: dict, commit: str) -> list[str]:
    review = folder / "review"
    shutil.rmtree(review, ignore_errors=True)
    review.mkdir(parents=True)
    files = [str(path) for path in sorted(folder.rglob("*")) if path.is_file() and review not in path.parents]
    known = "\n\n".join([f"Repository: {root}", *filter(None, facts), "Evidence files:\n" + "\n".join(files)])
    copy = (
        f"Make the throwaway copy first: `git clone --quiet {root} <a new temporary folder>`,"
        f" then `git checkout --quiet --detach {commit}` in it. Delete that folder when you are done."
    )

    if last:
        earlier = json.dumps([{"number": number, **old} for number, old in enumerate(blocking_before(last))], indent=1)
        since = f"Changed since: git diff {last['commit']}..HEAD\nEarlier goal:\n{last['goal']}"
        task = f"{(TOOLS / 'review_again.md').read_text()}\n\n{since}\n\nEarlier findings:\n{earlier}"
    else:
        answers = ", ".join(str(review / f"{angle}.json") for angle in angles())
        task = f"Findings to check: the `findings` in {answers}."

    texts = {} if last else {f"find-{angle}": (text, angle, FOUND) for angle, text in angles().items()}
    texts["verify"] = (f"{(TOOLS / 'review_verify.md').read_text()}\n\n{copy}\n\n{task}", "verify", JUDGED)

    for name, (text, answer, schema) in texts.items():
        finish = f"Finish by writing your whole answer to {review / answer}.json as JSON that fits this schema:"
        (review / f"{name}.md").write_text(f"{text}\n\n{known}\n\n{finish}\n{json.dumps(schema)}\n")

    (review / "brief.json").write_text(json.dumps(stamp(commit, last)))
    start = 'Start a fresh subagent for each brief, given only "Read <brief> and do what it says."'
    again = "Then run this check again."

    if last:
        return [start, f"Brief: {review / 'verify.md'}", again]

    finders = ", ".join(str(review / f"{name}.md") for name in texts if name != "verify")

    return [start, f"All at once: {finders}", f"Then, unless they all found nothing: {review / 'verify.md'}", again]


def load(path: pathlib.Path, schema: dict) -> dict | None:
    try:
        answer = json.loads(path.read_text())
    except (OSError, ValueError):
        return None

    return answer if headless.fits(answer, schema) else None


def lacks_comparison(answer: dict, folder: pathlib.Path) -> bool:
    return answer["changes_data"] and not ((folder / "old").is_dir() and (folder / "new").is_dir())


def read(folder: pathlib.Path, last: dict) -> dict:
    review = folder / "review"
    found = {angle: load(review / f"{angle}.json", FOUND) for angle in ([] if last else angles())}
    judged = load(review / "verify.json", JUDGED)
    suspects = [suspect for answer in found.values() if answer for suspect in answer["findings"]]
    needed = [f"find-{angle}" for angle, answer in found.items() if answer is None]

    if not needed and (last or suspects):
        newest = max([(review / f"{angle}.json").stat().st_mtime for angle in found], default=0)
        needed += ["verify"] if judged is None or (review / "verify.json").stat().st_mtime < newest else []

    if needed:
        return {"missing": [f"No answer that fits for {review / name}.md: start its subagent." for name in needed]}

    changes_data = last["changes_data"] if last else found["goal"]["changes_data"]

    if lacks_comparison({"changes_data": changes_data}, folder):
        return {"missing": [MISSING]}

    if not last and not suspects:
        return {"findings": [], "earlier": [], "changes_data": changes_data}

    answer = judged or {}

    if last:
        before = blocking_before(last)
        fates = {old["number"]: old["fate"] for old in answer["earlier"]}
        answer["earlier"] = [{**old, "fate": fates.get(number, "open")} for number, old in enumerate(before)]
        answer["findings"] = [old for old in answer["earlier"] if old["fate"] == "open"] + answer["findings"]

    if lacks_comparison(answer, folder):
        answer["findings"].append(
            {"place": "evidence", "problem": MISSING, "status": "confirmed", "severity": "important", "proof": ""}
        )

    return answer


def is_blocking(found: dict) -> bool:
    return found["status"] == "confirmed" and found["severity"] == "important"
