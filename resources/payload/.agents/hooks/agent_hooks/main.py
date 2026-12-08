from __future__ import annotations

import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

HOOK_MODULES = {
    "block-no-verify": "agent_hooks.block_no_verify",
    "broad-delete": "agent_hooks.broad_delete",
    "keep-cwd": "agent_hooks.keep_cwd",
    "missing-module": "agent_hooks.missing_module",
    "shell-reads": "agent_hooks.shell_reads",
    "verify-changes": "agent_hooks.verify_changes",
    "watch-pr": "agent_hooks.watch_pr",
}


def main() -> int:
    hook_name, *arguments = sys.argv[1:]
    hook = importlib.import_module(HOOK_MODULES[hook_name])

    return hook.main(arguments)


if __name__ == "__main__":
    sys.exit(main())
