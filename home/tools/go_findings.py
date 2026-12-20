import json
import pathlib
import re

LOCATION = re.compile(r"(\S+\.go):(\d+):\d+: (.*)")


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
