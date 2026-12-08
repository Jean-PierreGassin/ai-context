from __future__ import annotations

import importlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

HOOK_MODULES = {
    "block-no-verify": "agent_hooks.block_no_verify",
    "verify-changes": "agent_hooks.verify_changes",
    "watch-pr": "agent_hooks.watch_pr",
}


def main() -> int:
    hook_name, *arguments = sys.argv[1:]
    hook = importlib.import_module(HOOK_MODULES[hook_name])
    event = importlib.import_module("agent_hooks.event")

    try:
        return hook.main(arguments)
    finally:
        event.flush()


if __name__ == "__main__":
    sys.exit(main())
