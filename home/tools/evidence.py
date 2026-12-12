from __future__ import annotations

import difflib
import fnmatch
import hashlib
import pathlib

import recipe

PICTURES = {".png", ".jpg", ".jpeg", ".webp"}


def touches(files: list[str], patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(file, pattern) for file in files for pattern in patterns)


def texts(folder: pathlib.Path) -> dict[str, list[str]]:
    files = [path for path in sorted(folder.rglob("*")) if path.is_file()]

    return {str(path.relative_to(folder)): path.read_text(errors="replace").splitlines() for path in files}


def unapproved(folder: pathlib.Path) -> list[str]:
    old, new = texts(folder / "old"), texts(folder / "new")
    approved = set(texts(folder).get("approved.txt", []))
    found = []

    for name in sorted({*old, *new}):
        _, _, *changes = [*difflib.unified_diff(old.get(name, []), new.get(name, []), n=0, lineterm=""), "", ""]
        found += [f"{name}: {line}" for line in changes if line[:1] in {"+", "-"} and line not in approved]

    return found


def missing_data(folder: pathlib.Path) -> list[str]:
    parts = {"old": "output before the change", "new": "output after it", "input.txt": "which real input both used"}
    missing = [f"Data changed: add {name}, the {what}." for name, what in parts.items() if not (folder / name).exists()]

    return missing or [f"Not in approved.txt: {line}" for line in unapproved(folder)]


def missing_pictures(folder: pathlib.Path) -> list[str]:
    results = [path for path in folder.glob("result*") if path.suffix in PICTURES]
    missing = [
        f"{path.name} has no agreed target beside it: add {path.stem.replace('result', 'target', 1)} as a picture or .md."
        for path in results
        if not any(folder.glob(path.stem.replace("result", "target", 1) + ".*"))
    ]

    return missing if results else ["Something visible changed: add result.png and the agreed target.png or target.md."]


def missing(folder: pathlib.Path, files: list[str], recipe_text: str, committed_at: int) -> list[str]:
    visual = ["*.png", "*.jpg", "*.svg", "*.css", "*.scss", "*.vue", "*.tsx", "*.jsx", "*.html", "*.blade.php"]
    data = ["*migrations/*", "*.sql", "*.csv"]
    is_prose = all(touches([file], ["*.md", "*.txt", "LICENSE*"]) for file in files)
    needed = ["goal.md"] if is_prose else ["goal.md", "run.txt"]
    found = [f"Add {name} to {folder}." for name in needed if not (folder / name).is_file()]

    if touches(files, data + recipe.globs(recipe_text, "data")) or (folder / "new").exists():
        found += missing_data(folder)

    if touches(files, visual + recipe.globs(recipe_text, "visual")) or any(folder.glob("result*")):
        found += missing_pictures(folder)

    proofs = [*folder.glob("run.txt"), *folder.glob("result*"), *(folder / "new").rglob("*")]
    found += [
        f"{path.name} is older than the commit: run it again." for path in proofs if path.stat().st_mtime < committed_at
    ]

    return found


def fingerprints(folder: pathlib.Path) -> dict[str, str]:
    files = [path for path in sorted(folder.rglob("*")) if path.is_file()]

    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
