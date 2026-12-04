from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

CHECKS_DIRECTORY = Path(__file__).resolve().parent
MAXIMUM_REPORTED_FINDINGS = 15


def load_check(name: str) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name.replace("-", "_"), CHECKS_DIRECTORY / f"{name}.py")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)

    return module


def findings_for(paths: list[str]) -> list[str]:
    php_check = load_check("php-style-check")
    script_check = load_check("script-style-check")
    numbers = php_check.added_line_numbers()
    findings = []

    for path in paths:
        if path.endswith(".php"):
            findings += php_check.file_findings(path, numbers.get(path, set()))
        elif path.endswith(script_check.SLASH_COMMENT_FILES + script_check.HASH_COMMENT_FILES):
            findings += script_check.file_findings(path, numbers.get(path, set()))

    return findings


def main() -> int:
    findings = findings_for(sys.argv[1:])

    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:MAXIMUM_REPORTED_FINDINGS]))

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
