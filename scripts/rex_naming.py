#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import tempfile
from typing import Any

import state

HOOK_FILES = {".claude/settings.json": "claude", ".codex/hooks.json": "codex"}
STUBS = (".claude/skills/rex/SKILL.md", ".agents/skills/rex/SKILL.md")
FLAG = "--feature-session-naming"
FLAG_VALUE = re.compile(re.escape(FLAG) + r"(=[A-Za-z]+)?(?![A-Za-z0-9_-])")
STUB_GUIDE = re.compile(r"`rex __internal skill(?: " + re.escape(FLAG) + r"(?:=[A-Za-z]+)?)?`")
STUB_FLAGGED = "`rex __internal skill " + FLAG + "=false`"
LEDGER_NAME = "rex-naming.json"
SESSION_NAME_HOOK = "session-name.sh"


def hook_pattern(agent: str) -> re.Pattern[str]:
    return re.compile(r"rex __internal session-start --agent[ =]" + agent + r"(?![A-Za-z0-9_-])")


def hook_naming_off(command: str, agent: str) -> str:
    pattern = hook_pattern(agent)

    if not pattern.search(command):
        return command

    if FLAG_VALUE.search(command):
        return FLAG_VALUE.sub(FLAG + "=false", command)

    return pattern.sub(lambda found: found.group(0) + " " + FLAG + "=false", command, count=1)


def stub_naming_off(content: str) -> str:
    return STUB_GUIDE.sub(STUB_FLAGGED, content) if "rex-stub:" in content else content


def hook_commands(settings: Any) -> list[str]:
    events = settings.get("hooks") if isinstance(settings, dict) else None
    groups = [group for entries in events.values() if isinstance(entries, list) for group in entries] if isinstance(events, dict) else []
    hooks = [hook for group in groups if isinstance(group, dict) and isinstance(group.get("hooks"), list) for hook in group["hooks"]]

    return [hook["command"] for hook in hooks if isinstance(hook, dict) and isinstance(hook.get("command"), str)]


def read_text(path: pathlib.Path) -> str | None:
    if path.is_symlink() or not path.is_file():
        return None

    try:
        return path.read_text()
    except (OSError, UnicodeDecodeError):
        return None


def rex_hook(path: pathlib.Path, agent: str) -> str | None:
    text = read_text(path)

    try:
        settings = json.loads(text) if text is not None else None
    except ValueError:
        return None

    return next((command for command in hook_commands(settings) if hook_pattern(agent).search(command)), None)


def current_value(target: pathlib.Path, relative_path: str) -> str | None:
    if relative_path in HOOK_FILES:
        return rex_hook(target / relative_path, HOOK_FILES[relative_path])

    text = read_text(target / relative_path)

    return text if text is not None and "rex-stub:" in text else None


def naming_off(relative_path: str, value: str) -> str:
    return hook_naming_off(value, HOOK_FILES[relative_path]) if relative_path in HOOK_FILES else stub_naming_off(value)


def write_atomically(path: pathlib.Path, text: str) -> None:
    handle, temporary_path = tempfile.mkstemp(dir=path.parent, prefix=".ai-context.")

    with os.fdopen(handle, "w") as output:
        output.write(text)

    os.chmod(temporary_path, path.stat().st_mode & 0o777)
    os.replace(temporary_path, path)


def replace_hook(path: pathlib.Path, old: str, new: str) -> None:
    text = path.read_text()
    old_json = json.dumps(old, ensure_ascii=False)
    replaced = text.replace(old_json, json.dumps(new, ensure_ascii=False), 1) if text.count(old_json) == 1 else ""

    if not replaced or new not in hook_commands(json.loads(replaced)):
        settings = json.loads(text)
        replaced = json.dumps(settings, indent=2, ensure_ascii=False).replace(old_json, json.dumps(new, ensure_ascii=False), 1) + "\n"

    write_atomically(path, replaced)


def set_value(target: pathlib.Path, relative_path: str, old: str, new: str) -> None:
    if relative_path in HOOK_FILES:
        replace_hook(target / relative_path, old, new)
    else:
        write_atomically(target / relative_path, new)


def all_paths() -> list[str]:
    return [*HOOK_FILES, *STUBS]


def ledger_path(arguments: argparse.Namespace) -> pathlib.Path:
    return state.resolve_history_root(arguments.state_root, arguments.scope, arguments.target.resolve()) / LEDGER_NAME


def load_json(path: pathlib.Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}

    return loaded if isinstance(loaded, dict) else {}


def apply(arguments: argparse.Namespace) -> int:
    ledger = load_json(ledger_path(arguments))

    for relative_path in all_paths():
        value = current_value(arguments.target, relative_path)
        updated = naming_off(relative_path, value) if value is not None else None

        if updated is None or updated == value:
            continue

        print(relative_path)

        if not arguments.dry_run:
            set_value(arguments.target, relative_path, value, updated)
            ledger[relative_path] = {"before": value, "after": updated}

    if ledger and not arguments.dry_run:
        ledger_path(arguments).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_new(ledger_path(arguments), json.dumps(ledger, indent=2) + "\n")

    return 0


def write_new(path: pathlib.Path, text: str) -> None:
    if not path.exists():
        path.write_text("")
        path.chmod(0o600)

    write_atomically(path, text)


def naming_on(arguments: argparse.Namespace) -> int:
    found = False

    for relative_path in all_paths():
        value = current_value(arguments.target, relative_path)

        if value is not None and naming_off(relative_path, value) != value:
            print(relative_path)
            found = True

    return 0 if found else 1


def capture(arguments: argparse.Namespace) -> int:
    ledger = load_json(ledger_path(arguments))
    print(json.dumps({relative_path: current_value(arguments.target, relative_path) for relative_path in ledger}))

    return 0


def asks_for_names(target: pathlib.Path) -> bool:
    text = read_text(target / ".claude" / "settings.json")

    try:
        settings = json.loads(text) if text is not None else None
    except ValueError:
        return False

    return any(SESSION_NAME_HOOK in command for command in hook_commands(settings))


def undo(arguments: argparse.Namespace) -> int:
    path = ledger_path(arguments)
    ledger = load_json(path)
    captured = load_json(arguments.captured)

    if asks_for_names(arguments.target):
        return 0

    for relative_path, entry in ledger.items():
        before_rollback = captured.get(relative_path)
        now = current_value(arguments.target, relative_path)
        kept = before_rollback != entry.get("after")
        wanted = before_rollback if kept else entry.get("before")

        if kept:
            print(relative_path)

        if now is not None and wanted is not None and now != wanted:
            set_value(arguments.target, relative_path, now, wanted)

    path.unlink(missing_ok=True)

    return 0


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["apply", "naming-on", "capture", "undo"])
    parser.add_argument("--target", type=pathlib.Path, required=True)
    parser.add_argument("--scope", choices=["project", "global"], default="global")
    parser.add_argument("--state-root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--captured", type=pathlib.Path, default=pathlib.Path(os.devnull))
    parser.add_argument("--dry-run", action="store_true")

    return parser.parse_args()


def main() -> int:
    arguments = parse_arguments()
    commands = {"apply": apply, "naming-on": naming_on, "capture": capture, "undo": undo}

    return commands[arguments.command](arguments)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"ai-context rex naming: {error}", file=sys.stderr)
        raise SystemExit(1)
