from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

CHECKS_DIRECTORY = Path(__file__).resolve().parent
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
MAXIMUM_REPORTED_FINDINGS = 15
CATCH_ALL_FOLDERS = {"utils", "services", "common", "helpers"}


def load_check(name: str) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name.replace("-", "_"), CHECKS_DIRECTORY / f"{name}.py")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)

    return module


def catch_all_folder_findings(path: str, numbers: set[int], script_check: ModuleType) -> list[str]:
    if Path(path).parent.name.lower() not in CATCH_ALL_FOLDERS:
        return []

    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []

    is_new_file = script_check.is_new_file(path, lines, numbers)

    return [f"{path}:1 new file in a utils/services/common/helpers folder (put it with the feature that owns it)"] if is_new_file else []


def findings_for(paths: list[str]) -> list[str]:
    php_check = load_check("php-style-check")
    script_check = load_check("script-style-check")
    structure_check = load_check("structure-style-check")
    numbers = php_check.added_line_numbers()
    findings = []

    for path in paths:
        findings += catch_all_folder_findings(path, numbers.get(path, set()), script_check)

        if path.endswith(".php"):
            findings += php_check.file_findings(path, numbers.get(path, set()))
        elif path.endswith(script_check.CODE_FILES):
            findings += script_check.file_findings(path, numbers.get(path, set()))

        findings += structure_check.file_findings(path, numbers.get(path, set()))

    return findings


def main() -> int:
    findings = findings_for(sys.argv[1:])

    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:MAXIMUM_REPORTED_FINDINGS]))

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
