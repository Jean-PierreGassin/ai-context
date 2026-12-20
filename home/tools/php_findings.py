import json
import pathlib
import subprocess
import sys

from changes import added_lines, last_commit, rewritten_lines, untracked_lines

Finding = tuple[str, int, str]


def pint_findings(root: pathlib.Path, command: list[str], files: list[str]) -> list[Finding]:
    found = []

    for path in files:
        before = (root / path).read_text(errors="replace")
        stdin = [*command, f"--stdin-filename={path}", "-"]
        done = subprocess.run(stdin, input=before, cwd=root, capture_output=True, text=True, check=False)

        if done.returncode:
            sys.exit(done.stderr.strip() or done.stdout.strip() or done.returncode)

        after = done.stdout or before
        found += [(path, line, "pint would reformat this line") for line in rewritten_lines(before, after)]

    return found


def analysis_findings(root: pathlib.Path, tool: str, command: list[str], files: list[str]) -> list[Finding]:
    done = subprocess.run(
        [*command, {"rector": "--output-format=json", "phpstan": "--error-format=json"}[tool], *files],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )

    try:
        verdict = json.loads(done.stdout or "{}")
    except json.JSONDecodeError:
        sys.exit((done.stdout + done.stderr).strip() or done.returncode)

    if tool == "rector":
        changes = [(each["file"], change) for each in verdict.get("file_diffs", []) for change in each["changes"]]

        return [(path, change["line"], "rector " + change["rector"].rpartition("\\")[2]) for path, change in changes]

    general = verdict.get("errors") or []
    print("\n".join(map(str, general)), file=sys.stderr) if general else None

    return [
        (str(pathlib.Path(path).relative_to(root)), message.get("line", 0), message["message"])
        for path, file in (verdict.get("files") or {}).items()
        for message in file["messages"]
    ]


def report(root: pathlib.Path, tool: str, command: list[str], files: list[str]) -> int:
    if not files:
        return 0

    found = pint_findings(root, command, files) if tool == "pint" else analysis_findings(root, tool, command, files)
    added = added_lines(str(root), last_commit(str(root))) | untracked_lines(str(root))
    reported = [f"{path}:{line}: {text}" for path, line, text in dict.fromkeys(found) if line in added.get(path, {})]
    print("\n".join(reported)) if reported else None

    return 1 if reported else 0
