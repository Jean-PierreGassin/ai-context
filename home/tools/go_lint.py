import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time

from changes import rewritten_lines, root_of
from go_project import golangci_binary, golangci_config, golangci_text, modules, project_text
from report import report

LOCATION = re.compile(r"(\S+\.go):(\d+):\d+: (.*)")
GOLANGCI = ["golangci-lint", "run", "--output.json.path=stdout", "--path-mode=abs", "--allow-parallel-runners"]
GOLANGCI += ["--max-issues-per-linter=0", "--max-same-issues=0", "--output.text.path=stderr", "--show-stats=false"]


def ask(command: list[str], folder: pathlib.Path, deadline: float) -> tuple[int, str, str] | None:
    if not shutil.which(command[0]):
        raise SystemExit(f"go_lint: {pathlib.Path(command[0]).name} is missing, see go.dev/dl or golangci-lint.run")

    if (seconds := deadline - time.monotonic()) <= 0:
        return None

    pipe = subprocess.PIPE
    process = subprocess.Popen(command, cwd=folder, stdout=pipe, stderr=pipe, text=True, start_new_session=True)

    try:
        stdout, stderr = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        return None
    finally:
        os.killpg(process.pid, signal.SIGKILL) if process.poll() is None else None

    return process.returncode, stdout, stderr


def vet_findings(module: pathlib.Path, ran: tuple[int, str, str]) -> list[tuple[str, int, str]]:
    return [
        (each["posn"].rsplit(":", 2)[0], int(each["posn"].rsplit(":", 2)[1]), f"{name} {each['message']}")
        for unit in re.findall(r"^\{$.*?^\}$", ran[1] + ran[2], re.MULTILINE | re.DOTALL)
        for analyzers in json.loads(unit).values()
        for name, reports in analyzers.items()
        for each in (reports if isinstance(reports, list) else [])
    ] + [(str(module / path), int(line), text) for path, line, text in LOCATION.findall(ran[1] + ran[2])]


def golangci_findings(module: pathlib.Path, ran: tuple[int, str, str]) -> list[tuple[str, int, str]]:
    printed = json.loads(line[0]) if (line := re.search(r'^\{"Issues": ?.*$', ran[1], re.MULTILINE)) else {}
    issues = [] if (printed.get("Report") or {}).get("Error") else printed.get("Issues") or []

    return [
        (str(module / where[1]), int(where[2]), f"{issue['FromLinter']} {where[3]}")
        if (where := LOCATION.search(issue["Text"]))
        else (issue["Pos"]["Filename"], issue["Pos"]["Line"], f"{issue['FromLinter']} {issue['Text']}")
        for issue in issues
    ]


def lint(root: pathlib.Path, files: list[str]) -> int:
    guard_seconds = float(os.environ.get("LINT_SECONDS", "30"))
    deadline, found, skipped, seen = time.monotonic() + guard_seconds, [], set(), set()

    for module, paths in modules(root, files).items():
        packages = sorted({"./" + str((root / path).parent.relative_to(module)) for path in paths})
        runs = [(["go", "vet", "-json"], packages, vet_findings)]
        flags = golangci_config(root, module)
        golangci = [golangci_binary(root, module), *GOLANGCI[1:], *(flags or [])]
        runs += [(golangci, packages, golangci_findings)] * (flags is not None)

        for at, (prefix, targets, read) in enumerate(runs):
            if not (ran := ask([*prefix, *targets], module, deadline)):
                raise SystemExit(f"go_lint: {prefix[0]} ran out of time on a cold build, so commit again")

            if re.search(r"export data version|used to build golangci-lint is lower", ran[1] + ran[2]):
                raise SystemExit(f"go_lint: {prefix[0]} is older than this Go, so install one built with it")

            located = [(pathlib.Path(path), line, text) for path, line, text in read(module, ran)]
            vet_broke = read is vet_findings and not re.search(r"^\{$", ran[1] + ran[2], re.MULTILINE)
            vet_broke = vet_broke or re.search(r"^vet: ", ran[1] + ran[2], re.MULTILINE)
            unloaded = not located or vet_broke or any(text.startswith("typecheck ") for _, _, text in located)
            failed = ran[0] and unloaded
            runs[at + 1 : at + 1] = [(prefix, [target], read) for target in targets] * (failed and len(targets) > 1)

            if failed and len(targets) == 1:
                skipped.add(f"go_lint: {prefix[0]} {prefix[1]} skipped in {module}: {(ran[2] or ran[1]).strip()[:300]}")

            found += [
                (str(path.relative_to(root)), line, line, text)
                for path, line, text in located
                if path.is_relative_to(root) and not (text.startswith(("govet", "typecheck")) and (path, line) in seen)
            ]
            seen |= {(path, line) for path, line, _ in located}

    print("\n".join(sorted(skipped)), file=sys.stderr) if skipped else None

    return report(root, [finding for finding in found if finding[0] in files])


def gofmt(root: pathlib.Path, files: list[str]) -> int:
    found = []

    for module, paths in modules(root, files).items():
        text, config = project_text(root, module), golangci_text(root, module)
        listed = re.search(r"(?m)^formatters:(\n( .*)?)*?\n +enable:(.*\bgofmt\b|(\n +-.*)*?\n +- *gofmt\b)", config)

        if not (re.search(r"(?i)(?:\bgo|\$[({]go[)}])(?:[ \t]+|-)fmt\b|\bgofmt\b", text) or listed):
            continue

        if not shutil.which("gofmt"):
            raise SystemExit("go_lint: gofmt is missing, see go.dev/dl")

        simplify = re.search(r"\bgofmt\b[^\n]*[ \t]-s\b", text) or listed and "simplify: false" not in config

        for path in paths:
            before = (root / path).read_text(errors="replace")
            done = subprocess.run(
                ["gofmt", "-s"][: 1 + bool(simplify)],
                input=before,
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )

            if done.returncode:
                print(done.stderr.strip().replace("<standard input>", path), file=sys.stderr)
                return done.returncode

            found += [(path, n, n, "gofmt would reformat this line") for n in rewritten_lines(before, done.stdout)]

    return report(root, found)


def main(arguments: list[str]) -> int:
    tool, *given = arguments or [""]
    root, os.environ["GOTOOLCHAIN"] = pathlib.Path(root_of(".")), "local"
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    os.environ.pop("PWD", None)
    files = [str((pathlib.Path(path).parent.resolve() / pathlib.Path(path).name).relative_to(root)) for path in given]
    files = [path for path in files if not re.search(r"(?:^|/)(?:vendor|testdata|[._][^/]*)/", path)]

    sys.exit("usage: go_lint.py gofmt|lint <files>") if tool not in ("gofmt", "lint") else None
    return (gofmt(root, files) if tool == "gofmt" else lint(root, files)) if files else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
