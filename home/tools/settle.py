import contextlib
import json
import re
import sys

import pane
import panes
import tabs
from changes import root_of


def label_of(tab: str) -> str:
    windows = panes.rex("session", "inspect", panes.PANE, "--json")["windows"]

    return {window["window_id"]: window["label"] for window in windows}[tab]


def ask_for_title(tab: str, label: str, chat: str) -> None:
    known = tabs.facts(tab)
    is_left_over = label == known.get("title") and chat != known.get("chat")
    tabs.remember(tab, chat=chat)

    if not is_left_over and not is_unnamed(label):
        return

    problem = f"This tab's title, `{label}`, is from an earlier chat." if is_left_over else "This tab has no title."
    ask = (
        f"{problem} If the request says what the work is, give it one now, before anything else, or as soon as you "
        "know: `python3 ~/.agents/tools/pane.py move <repository folder> '<title>'`. It only moves and labels the tab, "
        "so do it for read-only requests too. Title: one to four plain words that show at a glance what this chat is "
        "for, such as `Orchestrator` or `Login timeout`. Run it again when the work becomes something else."
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ask}}))


def is_unnamed(label: str) -> bool:
    return bool(re.fullmatch(r"Window [0-9a-f]{8}", label))


def main() -> None:
    event = json.load(sys.stdin)

    with contextlib.suppress(panes.NoPaneError, LookupError):
        if not panes.PANE:
            return

        tab = panes.own_tab()["window_id"]
        label = label_of(tab)

        if event["hook_event_name"] == "UserPromptSubmit":
            ask_for_title(tab, label, event.get("session_id", ""))
        elif is_unnamed(label) and root_of(event["cwd"]):
            pane.move(event["cwd"])


if __name__ == "__main__":
    main()
