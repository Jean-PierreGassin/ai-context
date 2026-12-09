from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

CHECKS_DIRECTORY = Path(__file__).resolve().parent
LINTERS_PATH = CHECKS_DIRECTORY.parent / "linters" / "linters.py"
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
MAXIMUM_REPORTED_FINDINGS = 15
CATCH_ALL_FOLDERS = {"utils", "services", "common", "helpers"}


def load_module(name: str, path: Path) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    sys.modules[name] = module
    specification.loader.exec_module(module)

    return module


def load_check(name: str) -> ModuleType:
    return load_module(name.replace("-", "_"), CHECKS_DIRECTORY / f"{name}.py")


def catch_all_folder_findings(path: str, numbers: set[int], script_check: ModuleType) -> list[str]:
    if Path(path).parent.name.lower() not in CATCH_ALL_FOLDERS:
        return []

    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []

    is_new_file = script_check.is_new_file(path, lines, numbers)

    return [f"{path}:1 new file in a utils/services/common/helpers folder (put it with the feature that owns it)"] if is_new_file else []


def regex_findings(path: str, numbers: set[int], checks: dict[str, ModuleType]) -> list[str]:
    findings = catch_all_folder_findings(path, numbers, checks["script"])

    if path.endswith(".php"):
        findings += checks["php"].file_findings(path, numbers)
    elif path.endswith(checks["script"].CODE_FILES):
        findings += checks["script"].file_findings(path, numbers)

    return findings + checks["structure"].file_findings(path, numbers)


def findings_for(paths: list[str]) -> list[str]:
    checks = {"php": load_check("php-style-check"), "script": load_check("script-style-check"), "structure": load_check("structure-style-check")}
    numbers = checks["php"].added_line_numbers()
    linters = load_module("linters", LINTERS_PATH)
    paths = linters.owned_paths(paths)
    report = linters.lint(paths, numbers, linters.current_phase())
    linters.write_notices(report.notices)
    findings = []

    for path in paths:
        uncovered = [finding for finding in regex_findings(path, numbers.get(path, set()), checks) if not report.is_covered(path, finding)]
        findings += uncovered + report.findings.get(path, [])

    return findings


def main() -> int:
    findings = findings_for(sys.argv[1:])

    if findings:
        print("Fix each, or keep it and say why the rule does not apply:\n- " + "\n- ".join(findings[:MAXIMUM_REPORTED_FINDINGS]))

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
