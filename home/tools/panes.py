import fcntl
import json
import math
import os
import pathlib
import subprocess
import tempfile
from collections.abc import Sequence
from typing import Any

PANE = os.environ.get("REX_BLOCK", "")


class NoPaneError(Exception):
    pass


def rex(*arguments: str) -> Any:
    try:
        result = subprocess.run(["rex", *arguments], capture_output=True, text=True, check=True, timeout=10)

        return json.loads(result.stdout) if "--json" in arguments else result.stdout
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise NoPaneError(getattr(error, "stderr", "") or str(error)) from error


def own_tab() -> dict[str, str]:
    found = rex("whoami", "--json")

    if "window_id" not in found:
        raise NoPaneError("this pane no longer exists")

    return found


def areas(layout: dict) -> dict[str, list[float]]:
    if "split" not in layout:
        return {layout["block_id"]: layout["rect"]}

    return areas(layout["split"]["before"]) | areas(layout["split"]["after"])


def shares(tab: str) -> dict[str, list[float]]:
    windows = {window["window_id"]: window for window in rex("session", "inspect", PANE, "--json")["windows"]}
    layouts = [areas(layer["layout"]) for layer in windows[tab]["layers"]]

    return {pane: rect[2:] for layout in layouts for pane, rect in layout.items()}


def tab_size(tab: str) -> tuple[float, float]:
    own = json.loads(rex("block", "call", "-b", PANE, "size"))
    width, height = shares(tab)[PANE]

    return own["columns"] / width, own["rows"] / height


def place(kind: str, tab: str, size: tuple[float, float], others: list[str]) -> list[str]:
    found = shares(tab)
    anchor = max([pane for pane in others if pane in found] or [PANE], key=lambda pane: math.prod(found[pane]))
    columns, rows = (whole * share for whole, share in zip(size, found[anchor], strict=True))
    readable = {"run": 80, "follow": 110}[kind]
    fewest_rows = 8
    halves = 2

    if columns >= halves * readable and (anchor != PANE or kind == "run"):
        return ["-b", anchor, "--split=right"]

    if rows < halves * fewest_rows:
        raise NoPaneError("no room")

    return ["-b", anchor, "--split=below"]


def leave_running(script: str, *arguments: str, holding: Sequence[int] = ()) -> None:
    quiet = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
    subprocess.Popen(["sh", "-c", script, "sh", *arguments], start_new_session=True, pass_fds=holding, **quiet)


def show(kind: str, name: str, log: str) -> str:
    try:
        return open_pane(kind, name, log)
    except (LookupError, TypeError, ValueError) as error:
        raise NoPaneError(f"unexpected answer: {error}") from error


def open_pane(kind: str, name: str, log: str) -> str:
    label = f"{kind}: {name}"
    tab = own_tab()["window_id"]

    with pathlib.Path(tempfile.gettempdir(), "agent-panes.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        size = tab_size(tab)
        others = []

        for block in rex("block", "ls", "-s", PANE, "-w", tab, "--json")["blocks"]:
            shown = block.get("label") or ""

            if shown == label or shown.startswith("failed: "):
                rex("block", "close", block["block_id"])
            elif shown.startswith(f"{kind}: "):
                others.append(block["block_id"])

        split = ["split", *place(kind, tab, size, others), "--focus=false", "--shell=none", "--json", "--label", label]

        pane = rex(*split, "--", "tail", "-n", "+1", "-f", log)["block_ids"][0]
        leave_running("sleep 0.5", holding=[lock.fileno()])

        return pane


def finish(pane: str, name: str, log: str, code: int | None) -> None:
    if code:
        rex("block", "rename", pane, f"failed: {name}")
    elif code is None:
        pathlib.Path(log).unlink()
        rex("block", "close", pane)
    else:
        leave_running('sleep 5; rm "$2"; exec rex block close "$1"', pane, log)
