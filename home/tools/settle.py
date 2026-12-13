import contextlib
import json
import re
import sys

import pane
import panes
from changes import root_of


def is_unnamed() -> bool:
    tab = panes.own_tab()["window_id"]
    labels = {
        window["window_id"]: window["label"]
        for window in panes.rex("session", "inspect", panes.PANE, "--json")["windows"]
    }

    return bool(re.fullmatch(r"Window [0-9a-f]{8}", labels[tab]))


def main() -> None:
    event = json.load(sys.stdin)
    name, folder = event["hook_event_name"], event["cwd"]

    with contextlib.suppress(panes.NoPaneError, LookupError):
        if not panes.PANE or not is_unnamed():
            return

        if name == "UserPromptSubmit":
            ask = (
                "This chat's tab has no title. If the request says what the work is, give it one now, before anything "
                "else: `python3 ~/.agents/tools/pane.py move <repository folder> '<title>'`. It only moves and labels the "
                "tab, so do it for read-only requests too. Title: one to four plain words that show at a glance what this "
                "chat is for, such as `Orchestrator` or `Login timeout`."
            )
            print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "additionalContext": ask}}))
        elif root_of(folder):
            pane.move(folder)


if __name__ == "__main__":
    main()
