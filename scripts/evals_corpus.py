from __future__ import annotations

import hashlib
import pathlib
from collections.abc import Iterator

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_ROOT = REPOSITORY_ROOT / "evals" / "skills"
SKILLS_ROOT = REPOSITORY_ROOT / "resources" / "payload" / ".agents" / "skills"
CATEGORIES = (
    "normal",
    "counterexample",
    "project-precedence",
    "proportionality",
    "composition",
    "regression",
)


def skill_eval_roots() -> Iterator[pathlib.Path]:
    return (root for root in sorted(EVALS_ROOT.iterdir()) if root.is_dir())


def skill_document(skill: str) -> pathlib.Path:
    return SKILLS_ROOT / skill / "SKILL.md"


def skill_hash(skill: str) -> str:
    return hashlib.sha256(skill_document(skill).read_bytes()).hexdigest()
