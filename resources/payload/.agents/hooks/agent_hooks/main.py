from __future__ import annotations

import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

HOOK_MODULES = {
    "agent-isolation": "agent_hooks.agent_isolation",
    "block-no-verify": "agent_hooks.block_no_verify",
    "block-rex-new": "agent_hooks.block_rex_new",
    "block-sed-in-place": "agent_hooks.block_sed_in_place",
    "broad-delete": "agent_hooks.broad_delete",
    "explain-tool-errors": "agent_hooks.explain_tool_errors",
    "foreground-sleep": "agent_hooks.foreground_sleep",
    "keep-cwd": "agent_hooks.keep_cwd",
    "merge-gate": "agent_hooks.merge_gate",
    "missing-module": "agent_hooks.missing_module",
    "session-name": "agent_hooks.session_name",
    "shell-reads": "agent_hooks.shell_reads",
    "verify-changes": "agent_hooks.verify_changes",
    "watch-pr": "agent_hooks.watch_pr",
}
HOOK_EVENTS = {
    "agent-isolation": "PreToolUse",
    "block-no-verify": "PreToolUse",
    "block-rex-new": "PreToolUse",
    "broad-delete": "PreToolUse",
    "foreground-sleep": "PreToolUse",
    "keep-cwd": "PreToolUse",
    "merge-gate": "PreToolUse",
    "missing-module": "PostToolUseFailure",
    "session-name prompt": "UserPromptSubmit",
    "session-name start": "SessionStart",
    "shell-reads": "PostToolUse",
    "verify-changes before-tool": "PreToolUse",
    "verify-changes edit": "PostToolUse",
    "verify-changes turn": "Stop",
    "watch-pr": "PostToolUse",
}
FAIL_CLOSED_HOOKS = {"block-no-verify", "merge-gate"}
UNLOGGED_COMMANDS = {"session-name set", "verify-changes handoff"}


def label(hook_name: str, arguments: list[str]) -> str:
    return " ".join([hook_name, *arguments[:1]])


def main() -> int:
    from agent_hooks import health

    hook_name, *arguments = sys.argv[1:]
    hook_label = label(hook_name, arguments)

    def run_hook() -> int:
        return importlib.import_module(HOOK_MODULES[hook_name]).main(arguments)

    if hook_label in UNLOGGED_COMMANDS:
        return run_hook()

    return health.run(health.Hook(hook_label, HOOK_EVENTS.get(hook_label, ""), hook_name in FAIL_CLOSED_HOOKS), run_hook)


if __name__ == "__main__":
    sys.exit(main())
