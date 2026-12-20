import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time

from changes import rewritten_lines, root_of
from go_findings import golangci_findings, vet_findings
from go_project import golangci_binary, golangci_config, golangci_install, golangci_text, modules, project_text
from report import report

OLD_GO = {
    "go.mod requires go >=": "so install the Go it asks for from go.dev/dl",
    "export data version": "so rebuild golangci-lint with this Go ({install}), or if its pin predates this Go, raise the pin",
    "used to build golangci-lint is lower": "so rebuild golangci-lint with the Go go.mod asks for: {install}",
}
GOFMT_LISTED = re.compile(r"(?m)^formatters:(\n( .*)?)*?\n +enable:(.*\bgofmt\b|(\n +-.*)*?\n +- *gofmt\b)")
GOLANGCI = ["golangci-lint", "run", "--output.json.path=stdout", "--path-mode=abs", "--allow-parallel-runners"]
GOLANGCI += ["--max-issues-per-linter=0", "--max-same-issues=0", "--output.text.path=stderr", "--show-stats=false"]
GOLANGCI += ["--fix=false"]


def ask(command: list[str], folder: pathlib.Path, deadline: float) -> tuple[int, str, str] | None:
    if not shutil.which(command[0]):
        raise SystemExit(f"go_lint: {command[0]} is missing, so install Go from go.dev/dl")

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


def refuse_broken(ran: tuple[int, str, str], is_golangci: bool, module: pathlib.Path, install: str) -> None:
    if too_old := re.search(rf".{{0,200}}({'|'.join(map(re.escape, OLD_GO))}).{{0,100}}", ran[2] + "\n" + ran[1]):
        raise SystemExit(f"go_lint: {too_old[0].strip()}, {OLD_GO[too_old[1]].format(install=install)}")

    if is_golangci and ran[0] and not re.search(r'^\{"Issues"', ran[1], re.MULTILINE):
        said = next(iter((ran[2] or ran[1]).strip().splitlines()), "no output")
        raise SystemExit(f"go_lint: golangci-lint failed in {module}: {said[:300]}, so fix what it names")


def lint(root: pathlib.Path, files: list[str]) -> int:
    guard_seconds = float(os.environ.get("LINT_SECONDS", "30"))
    deadline, found, skipped, seen = time.monotonic() + guard_seconds, [], set(), set()

    for module, paths in modules(root, files).items():
        packages = sorted({"./" + str((root / path).parent.relative_to(module)) for path in paths})
        runs = [(["go", "vet", "-json"], packages, vet_findings)]
        flags = golangci_config(root, module)
        golangci = [golangci_binary(root, module), *GOLANGCI[1:], *(flags or [])]
        install = golangci_install(root, module)

        if flags is not None and shutil.which("go") and not shutil.which(golangci[0]):
            raise SystemExit(f"go_lint: golangci-lint is missing, so run {install}")

        runs += [(golangci, packages, golangci_findings)] * (flags is not None)

        for at, (prefix, targets, read) in enumerate(runs):
            if not (ran := ask([*prefix, *targets], module, deadline)):
                raise SystemExit(f"go_lint: {prefix[0]} ran out of time on a cold build, so commit again")

            refuse_broken(ran, read is golangci_findings, module, install)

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
                if path.is_relative_to(root)
                and not (text.startswith(("govet", "typecheck")) and (path, line) in seen)
                and not (text.startswith("gofmt ") and GOFMT_LISTED.search(golangci_text(root, module)))
            ]
            seen |= {(path, line) for path, line, _ in located}

    print("\n".join(sorted(skipped)), file=sys.stderr) if skipped else None

    return report(root, [finding for finding in found if finding[0] in files])


def gofmt(root: pathlib.Path, files: list[str]) -> int:
    found = []

    for module, paths in modules(root, files).items():
        text, config = project_text(root, module), golangci_text(root, module)
        listed = GOFMT_LISTED.search(config)

        if not (re.search(r"(?i)(?:\bgo|\$[({]go[)}])(?:[ \t]+|-)fmt\b|\bgofmt\b", text) or listed):
            continue

        if not shutil.which("gofmt"):
            raise SystemExit("go_lint: gofmt is missing, so install Go from go.dev/dl")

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
