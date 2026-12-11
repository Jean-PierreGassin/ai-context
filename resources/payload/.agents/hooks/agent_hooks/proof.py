from __future__ import annotations

import time
from collections.abc import Iterable

from agent_hooks import branch_changes, evidence, repository
from agent_hooks.state import JsonStore

HANDOFF = "handoff"
RUNTIME = "runtime"
VISUAL = "visual"
REVIEW = "review"
LABELS = {HANDOFF: "handoff checks", RUNTIME: "the change seen running", VISUAL: "a screenshot of the change", REVIEW: "an independent code review"}


def proofs() -> JsonStore:
    return JsonStore("verify-changes", "proofs")


def committed_head(root: str) -> str:
    return "" if repository.git(root, "status", "--porcelain") else branch_changes.head(root)


def record(commit: str, kind: str) -> None:
    kept_seconds = 30 * 24 * 60 * 60
    now = time.time()

    def add(stored: dict[str, dict[str, float]]) -> None:
        stored.setdefault(commit, {})[kind] = now

        for old in [known for known, kinds in stored.items() if max(kinds.values()) < now - kept_seconds]:
            del stored[old]

    if commit:
        proofs().update(add)


def missing(commit: str, files: Iterable[str]) -> list[str]:
    found_patterns = evidence.load_patterns()
    kinds = {evidence.file_kind(file, found_patterns) for file in files}
    needed = [HANDOFF, *sorted({evidence.NEEDS[kind] for kind in kinds if kind in evidence.NEEDS}), REVIEW]
    recorded = proofs().load().get(commit, {})

    return [LABELS[kind] for kind in needed if kind not in recorded]
