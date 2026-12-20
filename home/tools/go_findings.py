import json
import pathlib
import re

LOCATION = re.compile(r"(\S+\.go):(\d+):\d+: (.*)")
OLD_GO = {
    "go.mod requires go >=": "so install the Go it asks for from go.dev/dl",
    "export data version": "so rebuild golangci-lint with this Go ({install}), or if its pin predates this Go, raise the pin",
    "used to build golangci-lint is lower": "so rebuild golangci-lint with the Go go.mod asks for: {install}",
}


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


def refuse_broken(ran: tuple[int, str, str], *, is_golangci: bool, module: pathlib.Path, install: str) -> None:
    if too_old := re.search(rf".{{0,200}}({'|'.join(map(re.escape, OLD_GO))}).{{0,100}}", ran[2] + "\n" + ran[1]):
        raise SystemExit(f"go_lint: {too_old[0].strip()}, {OLD_GO[too_old[1]].format(install=install)}")

    if is_golangci and ran[0] and not re.search(r'^\{"Issues"', ran[1], re.MULTILINE):
        said = next(iter((ran[2] or ran[1]).strip().splitlines()), "no output")
        raise SystemExit(f"go_lint: golangci-lint failed in {module}: {said[:300]}, so fix what it names")
