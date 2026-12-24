import contextlib
import json
import re
import subprocess

import panes
from changes import STATE

TABS = STATE / "tabs"


def facts(tab: str) -> dict:
    with contextlib.suppress(OSError, ValueError):
        return json.loads((TABS / f"{tab}.json").read_text())

    return {}


def remember(tab: str, name: str, value: str) -> None:
    TABS.mkdir(parents=True, exist_ok=True)
    (TABS / f"{tab}.json").write_text(json.dumps(facts(tab) | {name: value}))


def label_of(tab: str) -> str:
    windows = panes.rex("session", "inspect", panes.PANE, "--json")["windows"]

    return {window["window_id"]: window["label"] for window in windows}[tab]


def is_unnamed(label: str) -> bool:
    return bool(re.fullmatch(r"Window [0-9a-f]{8}", label))


def retitle(tab: str, title: str) -> None:
    label = label_of(tab)

    if not is_unnamed(label) and label != facts(tab).get("title"):
        return print(f"The tab keeps `{label}`, which the user typed.")

    panes.rex("window", "rename", tab, title)

    return remember(tab, "title", title)


def is_on_screen(tab: str, session: str) -> bool:
    ask = 'if application "Rex" is running then tell application "Rex" to get id of current session'

    try:
        done = subprocess.run(["osascript", "-e", ask], capture_output=True, text=True, check=False, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False

    is_shown = done.stdout.strip().endswith(session)

    return is_shown and panes.rex("session", "inspect", panes.PANE, "--json").get("active_window_id") == tab


def show(tab: str, session: str) -> None:
    for client in panes.rex("client", "ls", "--json")["clients"]:
        info = client.get("info", {})

        if (info.get("kind"), info.get("platform")) == ("app", "macos"):
            app = client["client_id"]
            panes.rex("-C", app, "do", "session.select", f"session_id={session}", f"window_id={tab}")
