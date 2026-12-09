from __future__ import annotations

import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

HOOK_MODULES = {
    "block-no-verify": "agent_hooks.block_no_verify",
    "block-rex-new": "agent_hooks.block_rex_new",
    "block-sed-in-place": "agent_hooks.block_sed_in_place",
    "broad-delete": "agent_hooks.broad_delete",
    "explain-tool-errors": "agent_hooks.explain_tool_errors",
    "keep-cwd": "agent_hooks.keep_cwd",
    "merge-gate": "agent_hooks.merge_gate",
    "missing-module": "agent_hooks.missing_module",
    "release-gate": "agent_hooks.release_gate",
    "review-trigger": "agent_hooks.review_trigger",
    "session-name": "agent_hooks.session_name",
    "shell-reads": "agent_hooks.shell_reads",
    "verify-changes": "agent_hooks.verify_changes",
    "watch-pr": "agent_hooks.watch_pr",
}
HOOK_EVENTS = {
    "block-no-verify": "PreToolUse",
    "block-rex-new": "PreToolUse",
    "broad-delete": "PreToolUse",
    "keep-cwd": "PreToolUse",
    "merge-gate": "PreToolUse",
    "missing-module": "PostToolUseFailure",
    "release-gate": "PreToolUse",
    "review-trigger": "PreToolUse",
    "session-name prompt": "UserPromptSubmit",
    "session-name start": "SessionStart",
    "shell-reads": "PostToolUse",
    "verify-changes before-tool": "PreToolUse",
    "verify-changes edit": "PostToolUse",
    "verify-changes turn": "Stop",
    "verify-changes session-start": "SessionStart",
    "watch-pr": "PostToolUse",
}
CRASH_DECISIONS = {"block-no-verify": "deny", "merge-gate": "deny", "release-gate": "deny", "review-trigger": "ask"}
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

    return health.run(health.Hook(hook_label, HOOK_EVENTS.get(hook_label, ""), CRASH_DECISIONS.get(hook_name, "")), run_hook)


if __name__ == "__main__":
    sys.exit(main())
