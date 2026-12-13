import fcntl
import json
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


def sizes(tab: str) -> dict[str, tuple[float, float]]:
    windows = rex("session", "inspect", PANE, "--json")["windows"]
    layers = next(window["layers"] for window in windows if window["window_id"] == tab)
    shares = {pane: rect[2:] for layer in layers for pane, rect in areas(layer["layout"]).items()}
    own = json.loads(rex("block", "call", "-b", PANE, "size"))
    width, height = shares[PANE]

    return {pane: (own["columns"] * x / width, own["rows"] * y / height) for pane, (x, y) in shares.items()}


def place(kind: str, tab: str, others: list[str]) -> list[str]:
    found = sizes(tab)
    anchor = max(others or [PANE], key=lambda pane: found[pane][0] * found[pane][1])
    columns, rows = found[anchor]
    readable = {"run": 80, "follow": 110}[kind]
    fewest_rows = 8
    halves = 2

    if columns >= halves * readable and (others or kind == "run"):
        return ["-b", anchor, "--split=right"]

    if rows < halves * fewest_rows:
        raise NoPaneError("no room")

    return ["-b", anchor, "--split=below"]


def leave_running(script: str, *arguments: str, holding: Sequence[int] = ()) -> None:
    quiet = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
    subprocess.Popen(["sh", "-c", script, "sh", *arguments], start_new_session=True, pass_fds=holding, **quiet)


def show(kind: str, name: str, log: str) -> str:
    label = f"{kind}: {name}"
    tab = own_tab()["window_id"]

    with pathlib.Path(tempfile.gettempdir(), "agent-panes.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        others = []

        for block in rex("block", "ls", "-s", PANE, "-w", tab, "--json")["blocks"]:
            shown = block.get("label") or ""

            if shown == label or shown.startswith("failed: "):
                rex("block", "close", block["block_id"])
            elif shown.startswith(f"{kind}: "):
                others.append(block["block_id"])

        split = ["split", *place(kind, tab, others), "--focus=false", "--shell=none", "--json", "--label", label]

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
