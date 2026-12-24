import json
import pathlib
import re
import subprocess
import sys

from changes import rewritten_lines
from php_docblocks import needless_docblocks
from php_head import new_since_head
from report import changed

Finding = tuple[str, int, str]


def failure(output: str) -> str:
    booted = re.search(r"^Error: (.+)$", output, re.MULTILINE) if "bootstrap failed" in output else None
    crashed = re.search(r"^.*(?:crashed|memory limit|Allowed memory size).*$", output, re.MULTILINE)
    kept = [line for line in output.split("Stack trace:")[0].splitlines() if not re.match(r"(PHP )?Warning:", line)]
    kept = [crashed[0].strip()] if crashed else kept

    if booted:
        return f"Larastan could not start the Laravel app: {booted[1]}. Check the .env and PHP extensions."

    return "\n".join(kept).strip() or "the tool failed without saying why"


def verdict_of(done: subprocess.CompletedProcess) -> dict:
    if done.returncode and not done.stdout.lstrip().startswith("{"):
        sys.exit(failure(done.stdout + done.stderr))

    verdict = json.loads(done.stdout or "{}")
    entries = [each for key in ("errors", "fatal_errors") for each in verdict.get(key) or []]
    errors = [each["message"] for each in entries if isinstance(each, dict)]
    errors += [each for each in entries if isinstance(each, str)]

    if errors:
        sys.exit("\n".join(errors))

    return verdict


def pint_findings(root: pathlib.Path, command: list[str], files: list[str]) -> list[Finding]:
    listed = verdict_of(
        subprocess.run(
            [*command, "--test", "--format=json", *files], cwd=root, capture_output=True, text=True, check=False
        )
    ).get("files", [])
    named = [each.get("path") or each["name"] for each in listed]
    found = []

    for path in [file for file in files for name in named if f"/{name}".endswith(f"/{file}")]:
        before = (root / path).read_text(errors="replace")
        stdin = [*command, f"--stdin-filename={path}", "-"]
        done = subprocess.run(stdin, input=before, cwd=root, capture_output=True, text=True, check=False)

        if "--stdin-filename" in done.stdout + done.stderr:
            print(
                "php_lint: pint skipped, the project's pint is older than 1.26 and cannot read stdin", file=sys.stderr
            )
            return []

        found += [(path, line, "pint would reformat this line") for line in rewritten_lines(before, done.stdout)]

    return found


def diff_lines(diff: str) -> set[int]:
    lines = set()

    for hunk in re.split(r"^(?=@@ )", diff, flags=re.MULTILINE)[1:]:
        start, body = int(re.match(r"@@ -(\d+)", hunk)[1]), hunk.split("\n")[1:]
        before = "\n".join(line[1:] for line in body if line[:1] in (" ", "-"))
        after = "\n".join(line[1:] for line in body if line[:1] in (" ", "+"))
        lines |= {start - 1 + number for number in rewritten_lines(before, after)}

    return lines


def analysis_findings(root: pathlib.Path, tool: str, command: list[str], files: list[str]) -> list[Finding]:
    done = subprocess.run(
        [*command, {"rector": "--output-format=json", "phpstan": "--error-format=json"}[tool], *files],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )

    verdict = verdict_of(done)

    if tool == "rector":
        return [
            (
                each["file"],
                line,
                "rector "
                + (
                    ", ".join(name.rpartition("\\")[2] for name in each["applied_rectors"])
                    or "would change this line, such as importing a name"
                ),
            )
            for each in verdict.get("file_diffs", [])
            for line in diff_lines(each["diff"])
        ]

    return [
        (
            str(pathlib.Path(path.split(" (in context of ")[0]).relative_to(root)),
            message.get("line", 0),
            message["message"],
        )
        for path, file in (verdict.get("files") or {}).items()
        for message in file["messages"]
    ]


def report(root: pathlib.Path, tool: str, command: list[str], files: list[str]) -> int:
    if not files:
        return 0

    found = {
        "pint": lambda: pint_findings(root, command, files),
        "rector": lambda: analysis_findings(root, tool, command, files),
        "phpstan": lambda: analysis_findings(root, tool, command, files),
    }[tool]()
    added = changed(root)
    kept = [each for each in dict.fromkeys(found) if each[1] in added.get(each[0], {})]
    old_lines = [each for each in dict.fromkeys(found) if each not in kept]

    if tool == "phpstan":
        kept += new_since_head(root, command, files, found, old_lines)
        kept += needless_docblocks(
            root,
            {path: added[path] for path in files if path in added},
            found,
            lambda swap, some: analysis_findings(root, tool, [*command, *swap], some),
        )

    reported = [f"{path}:{line}: {text}" for path, line, text in kept]

    if not reported:
        return 0

    print("\n".join(reported))

    return 1
