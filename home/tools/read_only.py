from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse

import shell
from changes import SETTINGS, checkouts, setting, try_git

SECRET = re.compile(
    r"\.env\b(?!\.example)|\.ssh/|\.aws/|auth\.json|keychain|\bsecrets?\b \w|\bsecrets?$|\bauth (token|print)"
)


def only_reads(verbs: list[str]) -> bool:
    reading = (
        "blame|checks|describe|diff|events|fetch|find|get|history|info|issues|list|log|logs|ls|me|"
        "query|read|search|show|status|top|version|view|whoami"
    )
    writing = (
        "add|apply|approve|archive|cancel|close|create|delete|deploy|drop|edit|exec|execute|kill|mark|merge|move|post|promote|"
        "push|remove|reply|resolve|restart|rollback|save|scale|send|set|silence|stop|trigger|update|upload|write"
    )
    words = [verb.lower() for verb in verbs]

    return any(re.fullmatch(reading, word) for word in words) and not any(re.fullmatch(writing, word) for word in words)


def is_known_host(host: str) -> bool:
    recipes = [path.read_text() for path in (SETTINGS / "verify").glob("*.md")]
    written_down = " ".join([*setting("sources"), *recipes])

    return "." in host and (host in written_down or any(try_git(path, "grep", "-lF", host) for path in checkouts()))


def is_plain_request(command: shell.Command) -> bool:
    changes = r"-X.*|--request|--method|-d.*|--data.*|-F.*|-f.*|--field|--raw-field|--input|--json|-T.*|--upload.*|-K.*|--config"
    hosts = {urllib.parse.urlsplit(word).hostname or "" for word in command.words if "://" in word}
    is_expected = command.name == "gh" or bool(hosts) and all(map(is_known_host, hosts))

    return is_expected and not any(re.fullmatch(changes, word.split("=")[0]) for word in command.words)


def is_read(command: shell.Command) -> bool:
    sources = setting("sources")
    runs_code = {"npx", "bunx", "uvx", "node", "python", "python3", "ruby", "php", "perl", "make", "ssh", "osascript"}
    plain_words = [word for word in command.words if not word.startswith("-")][: len(("gh", "issue", "list"))]
    verbs = re.split(r"[ -]", " ".join(plain_words[1:]))

    if command.environment or command.name in runs_code or any(word.startswith("--output") for word in command.words):
        return False

    if command.name in {"cat", "head", "tail", "grep", "ls", "wc", "jq", "cut", "pwd", "echo", "which"}:
        return True

    if command.name == "curl" or verbs[:1] == ["api"]:
        return is_plain_request(command)

    is_known = command.name in {"gh", "git"} or not sources or command.name in " ".join(sources)

    return is_known and "-c" not in command.words and only_reads(verbs)


def is_allowed(event: dict) -> bool:
    name, given = event["tool_name"], event.get("tool_input", {})
    command_line = given.get("command") or ""

    if SECRET.search(f"{command_line} {given.get('file_path', '')} {given.get('path', '')}"):
        return False

    if name.startswith("mcp__"):
        return only_reads(re.split(r"[_\-.]|(?<=[a-z])(?=[A-Z])", name.split("__")[-1]))

    if name != "Bash":
        return name in {"Read", "Grep", "Glob", "ToolSearch", "StructuredOutput"}

    writes_file = re.search(r">(?!\s*/dev/null|&\d)", command_line)

    return not writes_file and all(map(is_read, shell.commands(command_line, event.get("cwd") or os.getcwd())))


def main() -> None:
    event = json.load(sys.stdin)
    decision = "allow" if is_allowed(event) else "deny"
    reason = "This run only reads. Put what should happen in `message` or `fixes`."
    output = {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    main()
