from __future__ import annotations

import importlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

HOOK_MODULES = {
    "block-no-verify": "agent_hooks.block_no_verify",
    "block-rex-new": "agent_hooks.block_rex_new",
    "block-sed-in-place": "agent_hooks.block_sed_in_place",
    "explain-tool-errors": "agent_hooks.explain_tool_errors",
    "merge-gate": "agent_hooks.merge_gate",
    "session-name": "agent_hooks.session_name",
    "verify-changes": "agent_hooks.verify_changes",
    "watch-pr": "agent_hooks.watch_pr",
}
HOOK_EVENTS = {
    "block-no-verify": "PreToolUse",
    "block-rex-new": "PreToolUse",
    "merge-gate": "PreToolUse",
    "session-name prompt": "UserPromptSubmit",
    "session-name start": "SessionStart",
    "verify-changes before-tool": "PreToolUse",
    "verify-changes edit": "PostToolUse",
    "verify-changes turn": "Stop",
    "verify-changes session-start": "SessionStart",
    "watch-pr": "PostToolUse",
}
FAIL_CLOSED_HOOKS = {"block-no-verify", "merge-gate"}
UNLOGGED_COMMANDS = {"session-name set", "verify-changes handoff"}


def label(hook_name: str, arguments: list[str]) -> str:
    return " ".join([hook_name, *arguments[:1]])


def main() -> int:
    from agent_hooks import event, health

    hook_name, *arguments = sys.argv[1:]
    hook_label = label(hook_name, arguments)

    def run_hook() -> int:
        try:
            return importlib.import_module(HOOK_MODULES[hook_name]).main(arguments)
        finally:
            event.flush()

    if hook_label in UNLOGGED_COMMANDS:
        return run_hook()

    return health.run(health.Hook(hook_label, HOOK_EVENTS.get(hook_label, ""), hook_name in FAIL_CLOSED_HOOKS), run_hook)


if __name__ == "__main__":
    sys.exit(main())
