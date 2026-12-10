#!/usr/bin/env python3
from __future__ import annotations

import importlib
import pathlib
import sys
import tempfile

sys.dont_write_bytecode = True
repository_root = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repository_root / "resources/payload/.agents/hooks"))
reported_once = importlib.import_module("agent_hooks.reported_once")


def same_key(first: str, second: str, roots: list[str]) -> bool:
    return reported_once.finding_key(first, roots) == reported_once.finding_key(second, roots)


def main() -> int:
    with tempfile.TemporaryDirectory() as root:
        pathlib.Path(root, "app.py").write_text("def grow():\n    total2 = 1\n")
        roots = [root]
        cases = [
            ("a count that changes keeps the finding", "app.py:1 function of 54 lines", "app.py:1 function of 55 lines", True),
            ("a count in brackets keeps the finding", "app.py:1 3 findings (limit 2)", "app.py:1 4 findings (limit 2)", True),
            ("a different rule number is a different finding", "app.py:2 E501 line too long", "app.py:2 E502 line too long", False),
            ("a different rule after a colon is a different finding", "app.py:2 rule:12 broken", "app.py:2 rule:13 broken", False),
            ("a different identifier is a different finding", "app.py:2 unused name total2", "app.py:2 unused name total3", False),
            ("a different parameter is a different finding", "app.py:2 parameter 1 has no annotation", "app.py:2 parameter 2 has no annotation", False),
            ("a different argument is a different finding", "app.py:2 argument 1 is unused", "app.py:2 argument 2 is unused", False),
            ("a different version is a different finding", "app.py:2 needs python 3.12", "app.py:2 needs python 3.13", False),
        ]
        failures = [label for label, first, second, expected in cases if same_key(first, second, roots) != expected]

    for label in failures:
        print("FAIL " + label, file=sys.stderr)

    if failures:
        return 1

    print(f"reported-once tests passed ({len(cases)} cases)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
