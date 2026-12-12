from __future__ import annotations

import pathlib

import headless
from evidence import PICTURES


def schema() -> dict:
    texts = {"type": "array", "items": {"type": "string"}}
    seen = {**texts, "description": "What each evidence file shows, one line per file"}
    verdict = {"type": "string", "enum": ["pass", "fail"]}

    return headless.strict_object({"seen": seen, "problems": texts, "unsure": texts, "verdict": verdict})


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


def review(root: str, base: str, folder: pathlib.Path, lost: list[str], kept: dict[str, str]) -> tuple[str, list[str]]:
    pictures = [str(path) for path in sorted(folder.rglob("*")) if path.suffix in PICTURES]
    answer = headless.ask(root, brief(base, folder, lost, kept), schema(), pictures)

    if not answer:
        raise SystemExit("final check: the reviewer gave no answer, so nothing was recorded. Run it again.")

    verdict = "fail" if answer["problems"] else answer["verdict"]

    return verdict, [*answer["problems"], *(f"unsure: {note}" for note in answer["unsure"])]
