import pathlib

import headless
from evidence import PICTURES


def schema() -> dict:
    texts = {"type": "array", "items": {"type": "string"}}
    seen = {**texts, "description": "What each evidence file shows, one line per file"}
    data = {"type": "boolean", "description": "Whether data, a calculation or a stored value changes"}
    verdict = {"type": "string", "enum": ["pass", "fail"]}

    return headless.strict_object(
        {"changes_data": data, "seen": seen, "problems": texts, "unsure": texts, "verdict": verdict}
    )


def brief(base: str, folder: pathlib.Path, lost: list[str], kept: dict[str, str]) -> str:
    files = [str(path) for path in sorted(folder.rglob("*")) if path.is_file()]
    parts = [
        pathlib.Path(__file__).with_suffix(".md").read_text(),
        f"Base commit: {base}\nDiff: git diff {base}...HEAD",
        "Evidence files:\n" + "\n".join(files),
        "Recipe lines removed since the last passed check:\n" + "\n".join(lost) if lost else "",
        "Kept style findings:\n" + "\n".join(f"{key} {reason}" for key, reason in kept.items()) if kept else "",
    ]

    return "\n\n".join(part for part in parts if part)


def review(root: str, base: str, folder: pathlib.Path, lost: list[str], kept: dict[str, str]) -> dict:
    pictures = [str(path) for path in sorted(folder.rglob("*")) if path.suffix in PICTURES]
    answer = headless.ask(root, brief(base, folder, lost, kept), schema(), pictures)

    if not answer:
        raise SystemExit("final check: no answer from the reviewer. In a sandbox, run it outside.")

    if answer["changes_data"] and not ((folder / "old").is_dir() and (folder / "new").is_dir()):
        answer["problems"] += ["It changes data or a calculation: add old/, new/ and input.txt from one real input."]

    return answer | {"verdict": "fail" if answer["problems"] else answer["verdict"]}
