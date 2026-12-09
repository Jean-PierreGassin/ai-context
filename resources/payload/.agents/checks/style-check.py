from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path
from types import ModuleType

CHECKS_DIRECTORY = Path(__file__).resolve().parent
LINTERS_PATH = CHECKS_DIRECTORY.parent / "linters" / "linters.py"
sys.dont_write_bytecode = sys.dont_write_bytecode or not sys.pycache_prefix
MAXIMUM_REPORTED_FINDINGS = 15
CATCH_ALL_FOLDERS = {"utils", "services", "common", "helpers"}
FINDING_RULE = re.compile(r"^.*?:\d+ (.*)$")
KEEP_HEADER = "Fix each, or keep it and list it under a Kept findings heading in your reply, with why the rule does not apply:"
STRICT_HEADER = "Fix each, these rules cannot be kept:"
LINTERS_MINIMUM_PYTHON = (3, 11)
OLD_PYTHON_NOTICE = "The personal linters need Python 3.11 or newer and none was found on PATH, so only the regex style rules ran."
NOTICES_VARIABLE = "VERIFY_CHANGES_NOTICES"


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


def write_notice(notice: str) -> None:
    notices_path = os.environ.get(NOTICES_VARIABLE, "")

    if not notices_path:
        print(notice, file=sys.stderr)
        return

    with open(notices_path, "a") as notices_file:
        notices_file.write(notice + "\n")


def findings_for(paths: list[str]) -> list[str]:
    checks = {"php": load_check("php-style-check"), "script": load_check("script-style-check"), "structure": load_check("structure-style-check")}
    numbers = checks["php"].added_line_numbers()

    if sys.version_info < LINTERS_MINIMUM_PYTHON:
        write_notice(OLD_PYTHON_NOTICE)

        return [finding for path in paths for finding in regex_findings(path, numbers.get(path, set()), checks)]

    linters = load_module("linters", LINTERS_PATH)
    paths = linters.owned_paths(paths)
    report = linters.lint(paths, numbers, linters.current_phase())
    linters.write_notices(report.notices)
    findings = []

    for path in paths:
        uncovered = [finding for finding in regex_findings(path, numbers.get(path, set()), checks) if not report.is_covered(path, finding)]
        findings += uncovered + report.findings.get(path, [])

    return findings


def strict_rules() -> list[str]:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))

    try:
        lines = (config_home / "agents" / "style-check").read_text().splitlines()
    except OSError:
        return []

    return [parts[1] for parts in (line.split(None, 1) for line in lines) if len(parts) == 2 and parts[0] == "strict"]


def is_strict(finding: str, rules: list[str]) -> bool:
    rule = FINDING_RULE.match(finding)

    return bool(rule) and rule.group(1).startswith(tuple(rules))


def section(header: str, findings: list[str]) -> list[str]:
    return [header + "\n- " + "\n- ".join(findings)] if findings else []


def main() -> int:
    findings = findings_for(sys.argv[1:])[:MAXIMUM_REPORTED_FINDINGS]
    rules = strict_rules()
    strict = [finding for finding in findings if is_strict(finding, rules)]
    keepable = [finding for finding in findings if finding not in strict]
    sections = section(KEEP_HEADER, keepable) + section(STRICT_HEADER, strict)

    if sections:
        print("\n".join(sections))

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
