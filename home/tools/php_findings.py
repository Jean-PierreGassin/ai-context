import json
import pathlib
import re
import subprocess
import sys
import tempfile

from changes import added_lines, last_commit, rewritten_lines, untracked_lines

Finding = tuple[str, int, str]


def verdict_of(done: subprocess.CompletedProcess) -> dict:
    if done.returncode and not done.stdout.lstrip().startswith("{"):
        sys.exit((done.stdout + done.stderr).strip() or 1)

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
    found = []

    if any("path" not in each for each in listed):
        print("php_lint: pint skipped, the project's pint is older than 1.26 and cannot read stdin", file=sys.stderr)
        return []

    for path in [each["path"] for each in listed]:
        before = (root / path).read_text(errors="replace")
        stdin = [*command, f"--stdin-filename={path}", "-"]
        done = subprocess.run(stdin, input=before, cwd=root, capture_output=True, text=True, check=False)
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
            (each["file"], line, "rector " + ", ".join(name.rpartition("\\")[2] for name in each["applied_rectors"]))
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


def new_since_head(root: pathlib.Path, command: list[str], files: list[str], found: list[Finding]) -> list[Finding]:
    archive = subprocess.run(["git", "archive", "HEAD"], cwd=root, capture_output=True, check=False)

    if not found or archive.returncode:
        return found

    with tempfile.TemporaryDirectory() as folder:
        head = pathlib.Path(folder)
        subprocess.run(["tar", "-x", "-C", folder], input=archive.stdout, check=True)

        if not (head / "vendor").exists():
            (head / "vendor").symlink_to(root / "vendor")

        config = pathlib.Path(command[command.index("-c") + 1])
        (head / ".head.neon").write_text(config.read_text().replace(str(root), folder))
        moved = [command[0], *(word.replace(str(root), folder) for word in command[1:])]
        moved[moved.index(str(config))] = str(head / ".head.neon")

        try:
            known = {
                (path, text)
                for path, _, text in analysis_findings(
                    head, "phpstan", moved, [path for path in files if (head / path).is_file()]
                )
            }
        except SystemExit:
            return []

    return [each for each in found if (each[0], each[2]) not in known]


def report(root: pathlib.Path, tool: str, command: list[str], files: list[str]) -> int:
    if not files:
        return 0

    found = {
        "pint": lambda: pint_findings(root, command, files),
        "rector": lambda: analysis_findings(root, tool, command, files),
        "phpstan": lambda: analysis_findings(root, tool, command, files),
    }[tool]()
    added = added_lines(str(root), last_commit(str(root))) | untracked_lines(str(root))
    kept = [each for each in dict.fromkeys(found) if each[1] in added.get(each[0], {})]
    old_lines = [each for each in dict.fromkeys(found) if each not in kept]

    if tool == "phpstan":
        kept += new_since_head(root, command, files, old_lines)

    reported = [f"{path}:{line}: {text}" for path, line, text in kept]

    if not reported:
        return 0

    print("\n".join(reported))

    return 1
