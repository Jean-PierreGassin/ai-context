import itertools
import json
import pathlib
import re
import shutil
import sys
import urllib.parse

import shell
from approvals import git_parts
from changes import SETTINGS, checkouts, hook_answer, setting, try_git
from github import action_of

SECRET = re.compile(
    r"\.env\b(?!\.example)|\.ssh/|\.aws/|auth\.json|keychain|secret|\bauth (token|print)"
    r"|(^|[|;&(])\s*(env|printenv|set|export|declare)\s*($|[|;&)])"
)


def only_reads(verbs: list[str]) -> bool:
    reading = (
        "blame|checks|describe|diff|events|fetch|find|get|history|info|issues|list|log|logs|ls|me|"
        "query|read|search|show|status|top|version|view|whoami"
    )
    writing = (
        "add|apply|approve|archive|cancel|close|create|delete|deploy|destroy|disable|drop|edit|exec|execute|kill|mark|merge|move|new|patch|post|promote|purge|put|"
        "push|remove|reply|rerun|resolve|restart|rm|rollback|save|scale|send|set|silence|start|stop|tag|terminate|trigger|untag|update|upload|write"
    )
    words = [verb.lower() for verb in verbs]

    return any(re.fullmatch(reading, word) for word in words) and not any(re.fullmatch(writing, word) for word in words)


def is_known_host(host: str) -> bool:
    recipes = [path.read_text() for path in (SETTINGS / "verify").glob("*.md")]
    written_down = "\n".join([*setting("sources"), *recipes])
    whole_host = rf"(^|[^A-Za-z0-9.-]){re.escape(host)}([^A-Za-z0-9-]|$)"
    is_written = re.search(whole_host, written_down, re.MULTILINE)

    return "." in host and bool(is_written or any(try_git(path, "grep", "-lE", whole_host) for path in checkouts()))


def is_page_load(words: list[str]) -> bool:
    harmless = (
        r"-[sSLIfkv]+|--(silent|show-error|location|head|fail|compressed)|-(w|m|sw)|--(write-out|max-time)|-o|/dev/null"
    )
    pairs = itertools.pairwise(words)
    others = [
        word
        for before, word in pairs
        if not re.fullmatch(harmless, word) and not re.fullmatch(r"-s?w|-m|--write-out|--max-time", before)
    ]
    hosts = [urllib.parse.urlsplit(word).hostname or "" for word in others]
    saves_file = "-o" in words and words[words.index("-o") + 1 :][:1] != ["/dev/null"]

    return bool(hosts) and not saves_file and all(map(is_known_host, hosts))


def is_plain_request(words: list[str]) -> bool:
    return not any(re.match(r"-i?[XfF]|--(method|field|raw-field|input)", word) for word in words)


def is_known_command(name: str) -> bool:
    sources = " ".join(setting("sources"))
    folder = str(pathlib.Path(shutil.which(name) or "/bin/none").parent)

    if sources:
        return bool(re.search(rf"(^|[^\w-]){re.escape(name)}($|[^\w-])", sources))

    return folder not in ("/bin", "/usr/bin", "/sbin", "/usr/sbin")


def is_read(command: shell.Command) -> bool:
    runs_code = {"npx", "bunx", "uvx", "node", "python", "python3", "ruby", "php", "perl", "make", "ssh", "osascript"}

    if (
        command.environment
        or command.name in runs_code
        or any(word.startswith(("--output", "--upload-pack", "--open-files", "-O")) for word in command.words)
    ):
        return False

    if command.name in {"cat", "head", "tail", "grep", "ls", "wc", "jq", "cut", "pwd", "echo", "which"}:
        return True

    return is_tool_read(command)


def is_tool_read(command: shell.Command) -> bool:
    if command.name == "curl":
        return is_page_load(command.words)

    if command.name == "git":
        return "-c" not in command.words and only_reads([git_parts(command)[1]])

    return is_other_read(command)


def is_other_read(command: shell.Command) -> bool:
    plain_words = [word for word in command.words if not word.startswith("-")][: len(("gh", "issue", "list"))]
    verbs = re.split(r"[ -]", " ".join(plain_words[1:]))

    if command.name == "gh" and verbs[:1] == ["api"]:
        return is_plain_request(command.words)

    if command.name == "gh":
        return only_reads(action_of(command).split()) or action_of(command).startswith("search ")

    return is_known_command(command.name) and "-c" not in command.words and only_reads(verbs)


def is_allowed(event: dict) -> bool:
    name, given = event["tool_name"], event.get("tool_input", {})
    command_line = given.get("command") or ""

    places = " ".join(str(given.get(key, "")) for key in ("file_path", "path", "glob"))

    if SECRET.search(f"{command_line} {places}".strip()):
        return False

    if name != "Bash":
        return is_tool_allowed(name)

    writes_file = re.search(r">(?!\s*/dev/null|&\d)", command_line)

    return not writes_file and all(
        map(is_read, shell.commands(command_line, event.get("cwd") or str(pathlib.Path.cwd())))
    )


def is_tool_allowed(name: str) -> bool:
    if name.startswith("mcp__"):
        return only_reads(re.split(r"[_\-.]|(?<=[a-z])(?=[A-Z])", name.split("__")[-1]))

    return name in {"Read", "Grep", "Glob", "ToolSearch", "StructuredOutput"}


def main() -> None:
    event = json.load(sys.stdin)
    decision = "allow" if is_allowed(event) else "deny"
    print(hook_answer(permissionDecision=decision, permissionDecisionReason="Only read. Use `message` or `fixes`."))


if __name__ == "__main__":
    main()
