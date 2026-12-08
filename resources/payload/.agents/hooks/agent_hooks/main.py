from __future__ import annotations

import importlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

HOOK_MODULES = {
    "block-no-verify": "agent_hooks.block_no_verify",
    "block-sed-in-place": "agent_hooks.block_sed_in_place",
    "explain-tool-errors": "agent_hooks.explain_tool_errors",
    "verify-changes": "agent_hooks.verify_changes",
    "watch-pr": "agent_hooks.watch_pr",
}


def main() -> int:
    hook_name, *arguments = sys.argv[1:]
    hook = importlib.import_module(HOOK_MODULES[hook_name])

    return hook.main(arguments)


if __name__ == "__main__":
    sys.exit(main())
