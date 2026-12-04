from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

RULES_DIRECTORY = Path(__file__).resolve().parent / "rules"
AUTOLOAD = Path(__file__).resolve().parent / "autoload.php"
RULE_NAMESPACE = "PersonalPHPStan\\Rules\\"
IDENTIFIER_PREFIX = "personal."
PROJECT_CONFIGURATIONS = ("phpstan-baselined.neon", "phpstan.neon", "phpstan.neon.dist")
ANALYSED_DIRECTORY = "app/"
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], capture_output=True, text=True, check=False).stdout


def trunk_base() -> str:
    trunk = git("rev-parse", "--abbrev-ref", "origin/HEAD").strip() or "origin/master"

    return git("merge-base", "HEAD", trunk).strip() or "HEAD"


def added_lines(root: Path) -> tuple[dict[str, set[int]], set[str]]:
    lines: dict[str, set[int]] = {}
    current = None

    for row in git("diff", "-U0", "--no-color", trunk_base()).splitlines():
        if row.startswith("+++ "):
            current = row[6:] if row.startswith("+++ b/") else None
        elif current and (match := HUNK.match(row)):
            start, count = int(match[1]), int(match[2] or 1)
            lines.setdefault(str(root / current), set()).update(range(start, start + count))

    untracked = {str(root / path) for path in git("ls-files", "--others", "--exclude-standard").splitlines()}

    return lines, untracked


def configuration(root: Path, cache: Path) -> Path:
    includes = [f"    - {root / name}" for name in PROJECT_CONFIGURATIONS if (root / name).is_file()][:1]
    rules = [f"    - {RULE_NAMESPACE}{rule.stem}" for rule in sorted(RULES_DIRECTORY.glob("*.php"))]
    generated = cache / "rules.neon"
    generated.write_text("\n".join(["includes:", *includes, "", "parameters:", f"    tmpDir: {cache}", "", "rules:", *rules, ""]))

    return generated


def analysed_files(files: list[str]) -> list[str]:
    return [file for file in files if file.startswith(ANALYSED_DIRECTORY) and file.endswith(".php") and not file.endswith(".blade.php")]


def main(files: list[str]) -> int:
    files = analysed_files(files)

    if not files or not Path("vendor/bin/phpstan").exists():
        return 0

    root = Path.cwd().resolve()
    cache_home = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    cache = cache_home / "agents-phpstan" / hashlib.sha1(str(root).encode()).hexdigest()[:12]
    cache.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        ["./vendor/bin/phpstan", "analyse", "-c", str(configuration(root, cache)), "-a", str(AUTOLOAD), "--error-format=json", "--no-progress",
         "--memory-limit=2G", *files],
        capture_output=True,
        text=True,
        check=False,
    )

    try:
        report = json.loads(completed.stdout[completed.stdout.index('{"totals"'):])
    except (ValueError, json.JSONDecodeError):
        print(f"bundled PHPStan rules did not run: {(completed.stderr or completed.stdout).strip()[:400]}")
        return 1

    lines, untracked = added_lines(root)
    findings = []

    for path, result in report.get("files", {}).items():
        resolved = str(Path(path).resolve())
        whole_file = resolved in untracked or not resolved.startswith(str(root) + os.sep)

        for message in result.get("messages", []):
            if not str(message.get("identifier", "")).startswith(IDENTIFIER_PREFIX):
                continue

            if whole_file or message.get("line") in lines.get(resolved, set()):
                findings.append(f"{os.path.relpath(resolved, root)}:{message.get('line')} {message['message']}")

    for finding in findings:
        print(finding)

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
