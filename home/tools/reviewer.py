import concurrent.futures
import json
import pathlib
import re
import tempfile

import headless
from changes import try_git
from evidence import PICTURES

TOOLS = pathlib.Path(__file__).parent
TEXT = {"type": "string"}


def choice(*options: str) -> dict:
    return {"type": "string", "enum": [*options]}


def listed(**properties: dict) -> dict:
    return {"type": "array", "items": headless.strict_object(properties)}


def angles() -> dict[str, str]:
    start, *parts = re.split(r"^## (?=\w+$)", (TOOLS / "review_find.md").read_text(), flags=re.MULTILINE)

    return {part.partition("\n")[0]: start + part for part in parts}


def find(root: str, facts: str, pictures: list[str]) -> dict:
    schema = headless.strict_object(
        {"findings": listed(place=TEXT, problem=TEXT, how_to_show=TEXT), "changes_data": {"type": "boolean"}}
    )

    def look(angle: str) -> dict:
        shown = tuple(pictures) if angle == "goal" else ()
        way = headless.Way(shown, is_cheap=True)

        return headless.ask(root, f"{angles()[angle]}\n\n{facts}", schema, way)

    with concurrent.futures.ThreadPoolExecutor() as pool:
        answers = dict(zip(angles(), pool.map(look, angles()), strict=True))

    if not all(answers.values()):
        return {}

    return {
        "findings": [found for answer in answers.values() for found in answer["findings"]],
        "changes_data": answers["goal"]["changes_data"],
    }


def verify(root: str, text: str, pictures: list[str]) -> dict:
    status, severity = choice("confirmed", "unproven", "wrong"), choice("important", "nit", "already_there")
    schema = headless.strict_object(
        {
            "findings": listed(place=TEXT, problem=TEXT, status=status, severity=severity, proof=TEXT),
            "earlier": listed(number={"type": "integer"}, fate=choice("fixed", "open", "wrong")),
            "changes_data": {"type": "boolean"},
        }
    )

    with tempfile.TemporaryDirectory() as folder:
        copy = f"{folder}/copy"
        try_git(root, "worktree", "add", "--quiet", "--detach", copy, "HEAD")

        try:
            return headless.ask(copy, text, schema, headless.Way(tuple(pictures), runs_code=True))
        finally:
            try_git(root, "worktree", "remove", "--force", copy)


def lacks_comparison(answer: dict, folder: pathlib.Path) -> bool:
    return answer.get("changes_data", False) and not ((folder / "old").is_dir() and (folder / "new").is_dir())


def review(root: str, folder: pathlib.Path, facts: list[str], last: dict) -> dict:
    pictures = [str(path) for path in sorted(folder.rglob("*")) if path.suffix in PICTURES]
    files = [str(path) for path in sorted(folder.rglob("*")) if path.is_file()]
    known = "\n\n".join([*filter(None, facts), "Evidence files:\n" + "\n".join(files)])
    rules = (TOOLS / "review_verify.md").read_text()
    found = {"changes_data": last["changes_data"]} if last else find(root, known, pictures)

    missing = "It changes data or a calculation: add old/, new/ and input.txt from one real input."

    if lacks_comparison(found, folder):
        return {"missing": missing}

    if found and not last and not found["findings"]:
        return found | {"earlier": []}

    if last:
        before = [old for old in last["findings"] if is_blocking(old)]
        earlier = json.dumps([{"number": number, **old} for number, old in enumerate(before)], indent=1)
        again = (TOOLS / "review_again.md").read_text()
        since = f"Changed since: git diff {last['commit']}..HEAD\nEarlier goal:\n{last['goal']}"
        task = f"{again}\n\n{since}\n\nEarlier findings:\n{earlier}"
    else:
        task = f"Findings to check:\n{json.dumps(found.get('findings', []), indent=1)}"

    answer = verify(root, f"{rules}\n\n{known}\n\n{task}", pictures) if found else {}

    if not answer:
        raise SystemExit("final check: no answer from the reviewer. In a sandbox, run it outside.")

    if last:
        fates = {old["number"]: old["fate"] for old in answer["earlier"]}
        answer["earlier"] = [{**old, "fate": fates.get(number, "open")} for number, old in enumerate(before)]
        answer["findings"] = [old for old in answer["earlier"] if old["fate"] == "open"] + answer["findings"]

    if lacks_comparison(answer, folder):
        answer["findings"].append(
            {"place": "evidence", "problem": missing, "status": "confirmed", "severity": "important", "proof": ""}
        )

    return found | answer


def is_blocking(found: dict) -> bool:
    return found["status"] == "confirmed" and found["severity"] == "important"
