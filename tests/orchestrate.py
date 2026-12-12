#!/usr/bin/env python3
"""Tests for the orchestrate skill's boards and repository sessions, against a stubbed rex."""
from __future__ import annotations

import concurrent.futures
import datetime
import fcntl
import json
import os
import pathlib
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
PAYLOAD = REPO_ROOT / "resources" / "payload" / ".agents"

REX_STUB = r'''#!/usr/bin/env python3
import json
import os
import pathlib
import sys

arguments = sys.argv[1:]
scenario_path = pathlib.Path(os.environ["REX_STUB_SCENARIO"])
scenario = json.loads(scenario_path.read_text())
with open(os.environ["REX_STUB_CALLS"], "a") as handle:
    handle.write(" ".join(arguments) + "\n")

if scenario.get("fail"):
    sys.stderr.write("rex timed out\n")
    sys.exit(1)


def option(name):
    return arguments[arguments.index(name) + 1]


if arguments[:2] == ["session", "list"]:
    print(json.dumps({"sessions": scenario["sessions"]}))
elif arguments[:2] == ["window", "new"]:
    session = option("-s")
    label = arguments[arguments.index("--json") + 1]
    taken = sum(1 for windows in scenario["windows"].values() for window in windows if window["window_id"].startswith("window:added"))
    suffix = "-" + str(taken + 1) if taken else ""
    scenario["windows"].setdefault(session, []).append({"window_id": "window:added" + suffix, "label": label, "block_ids": ["block:added" + suffix]})
    scenario_path.write_text(json.dumps(scenario))
    print(json.dumps({"window_id": "window:added" + suffix, "block_ids": ["block:added" + suffix]}))
elif arguments[:2] == ["window", "close"]:
    session = option("-s")
    closing = arguments[4:]
    if set(closing) & set(scenario.get("refuse_close", [])):
        sys.stderr.write("rex refused to close\n")
        sys.exit(1)
    scenario["windows"][session] = [window for window in scenario["windows"][session] if window["window_id"] not in closing]
    scenario_path.write_text(json.dumps(scenario))
elif arguments[0] == "new":
    label = arguments[arguments.index("--window") + 1]
    scenario["sessions"].append({"session_id": "session:created", "label": arguments[1]})
    scenario["windows"]["session:created"] = [{"window_id": "window:first", "label": label, "block_ids": ["block:first-new"]}]
    scenario_path.write_text(json.dumps(scenario))
    print(json.dumps({"session_id": "session:created", "initial_windows": [{"window_id": "window:first", "block_ids": ["block:first-new"]}]}))
elif arguments[0] == "events":
    import time
    session = option("-s") if "-s" in arguments else "server"
    time.sleep(scenario.get("event_delay", 0))
    if session in scenario.get("events", {}) and scenario.get("after_events"):
        scenario["status"].update(scenario.pop("after_events"))
        for gone in scenario.pop("after_gone", []):
            scenario["windows"] = {listed: [window for window in windows if window["window_id"] != gone] for listed, windows in scenario["windows"].items()}
        for opened, windows in scenario.pop("after_windows", {}).items():
            scenario["windows"].setdefault(opened, []).extend(windows)
        scenario_path.write_text(json.dumps(scenario))
    for name in scenario.get("events", {}).get(session, []):
        block_event = {"type": "block_event", "payload": {"name": name, "block_id": "block:first"}}
        event = {"type": "session_event", "payload": {"event": block_event if name.startswith("program_") else {"type": name, "payload": {}}}}
        event = {"type": name, "payload": {}} if name == "session_created" else event
        print(json.dumps(event), flush=True)
    time.sleep(30)
elif arguments[0] == "kill":
    scenario["sessions"] = [listed for listed in scenario["sessions"] if listed["session_id"] != arguments[1]]
    scenario["windows"].pop(arguments[1], None)
    scenario_path.write_text(json.dumps(scenario))
elif arguments[:2] == ["window", "ls"]:
    session = option("-s")
    if session not in scenario["windows"]:
        sys.stderr.write("session not found\n")
        sys.exit(1)
    windows = [
        {"window_id": window["window_id"], "label": window["label"], "layers": [{"blocks": [{"block_id": block, "label": scenario.get("block_labels", {}).get(block, "shell")} for block in window["block_ids"]]}]}
        for window in scenario["windows"][session]
    ]
    print(json.dumps({"session_id": session, "windows": windows}))
elif arguments[:2] == ["block", "call"] and arguments[-1] == "process":
    if option("-b") in scenario.get("unanswered", []):
        sys.stderr.write("block not found\n")
        sys.exit(1)
    foreground = scenario.get("foreground", {}).get(option("-b"), "zsh")
    last_exit = {"code": 0} if option("-b") in scenario.get("exited", []) else None
    folder = scenario.get("folders", {}).get(option("-b"), "")
    print(json.dumps({"child": {"name": "zsh", "cwd": folder}, "foreground": {"name": foreground, "cwd": folder} if foreground else None, "last_exit": last_exit}))
elif arguments[:2] == ["block", "call"] and arguments[-1] == "program_resume_records":
    print(json.dumps({"records": scenario.get("resume_records", {}).get(option("-b"), [])}))
elif arguments[0] == "whoami":
    print(json.dumps({"window_id": scenario.get("whoami", ""), "session_id": scenario.get("whoami_session", "")}))
elif arguments[:2] == ["window", "move"]:
    session = option("-s")
    moving = next(window for window in scenario["windows"][session] if window["window_id"] == arguments[4])
    rest = [window for window in scenario["windows"][session] if window is not moving]
    rest.insert(int(option("--index")) - 1, moving)
    scenario["windows"][session] = rest
    scenario_path.write_text(json.dumps(scenario))
elif arguments[:2] == ["session", "move"]:
    moving = next(listed for listed in scenario["sessions"] if listed["session_id"] == arguments[2])
    rest = [listed for listed in scenario["sessions"] if listed is not moving]
    rest.insert(int(option("--index")) - 1, moving)
    scenario["sessions"] = rest
    scenario_path.write_text(json.dumps(scenario))
elif arguments[0] == "split":
    window = next(window for window in scenario["windows"][option("-s")] if window["window_id"] == option("-w"))
    window["block_ids"].append("block:panel")
    scenario.setdefault("block_labels", {})["block:panel"] = option("--label")
    scenario_path.write_text(json.dumps(scenario))
    print(json.dumps({"block_id": "block:panel"}))
elif arguments[:2] == ["block", "call"] and arguments[-1] == "program_status":
    block = option("-b")
    if block not in scenario["status"]:
        sys.stderr.write("block not found\n")
        sys.exit(1)
    stamp = scenario.get("stamps", {}).get(block, "")
    message = scenario.get("messages", {}).get(block, "")
    print(json.dumps({"records": [{"state": state, "app": "claude-code", "updated_at": stamp, "msg": message, **({"id": "task-" + str(index)} if index else {})} for index, state in enumerate(scenario["status"][block])]}))
elif arguments[:2] == ["api", "call"] and arguments[4] == "session.view":
    print(json.dumps(scenario.get("view", {})))
elif arguments[:2] == ["api", "call"] and arguments[4] == "session.resize_pane":
    pass
elif arguments[:2] == ["block", "call"] and arguments[-1] == "size":
    rows = scenario.get("rows", {}).get(option("-b"), 0)
    print(json.dumps({"rows": rows, "desired": [] if option("-b") in scenario.get("unseen", []) else [{"rows": rows}]}))
elif arguments[0] in ("send", "send-key"):
    if arguments[0] in scenario.get("refuse", []):
        sys.stderr.write("rex refused to type\n")
        sys.exit(1)
    if arguments[-1] == "/clear" and "screen_after_clear" in scenario:
        scenario.setdefault("screens", {})[option("-b")] = scenario.pop("screen_after_clear")
        scenario_path.write_text(json.dumps(scenario))
    if arguments[-1] in scenario.get("screens_after_key", {}):
        scenario.setdefault("screens", {})[option("-b")] = scenario["screens_after_key"].pop(arguments[-1])
        scenario_path.write_text(json.dumps(scenario))
elif arguments[0] == "open" and scenario.get("client_elsewhere"):
    pass
elif arguments[0] == "capture":
    print(scenario.get("screens", {}).get(option("-b"), ""))
elif arguments[:2] == ["block", "call"] and arguments[-1] == "title":
    print(json.dumps({"title": scenario.get("titles", {}).get(option("-b"), "")}))
else:
    sys.stderr.write("unexpected rex call: " + " ".join(arguments) + "\n")
    sys.exit(1)
'''

AREA_SESSION = {"session_id": "session:area", "label": "Billing"}


class OrchestrateTests(unittest.TestCase):
    def setUp(self) -> None:
        source_stub = r'''#!/usr/bin/env python3
import json
import os
import pathlib
import sys

arguments = sys.argv[1:]
scenario = json.loads(pathlib.Path(os.environ["REX_STUB_SCENARIO"]).read_text())
tool = pathlib.Path(sys.argv[0]).name
with open(os.environ["REX_STUB_CALLS"], "a") as handle:
    handle.write(tool + " " + " ".join(arguments) + "\n")
if tool == "gh" and arguments[:2] == ["pr", "view"]:
    answer = scenario.get("pull_requests", {}).get(arguments[arguments.index("-R") + 1] + "#" + arguments[2])
elif tool == "gh" and arguments[:1] == ["api"] and arguments[1].startswith("users/"):
    answer = scenario.get("users", {}).get(arguments[1].removeprefix("users/"))
elif tool == "gh" and arguments == ["api", "user"]:
    answer = scenario.get("account")
elif tool == "gh" and "user/repos" in arguments:
    answer = scenario.get("repositories")
elif tool == "gh" and "--slurp" in arguments:
    answer = scenario.get("issue_pages")
else:
    answer = scenario.get(tool)
if answer is None:
    sys.stderr.write(tool + " failed\n")
    sys.exit(1)
print(json.dumps(answer))
'''

        self.root = pathlib.Path(tempfile.mkdtemp(prefix="ai-context-orchestrate-"))
        self.install = self.root / "install root"
        shutil.copytree(PAYLOAD, self.install / ".agents", ignore=shutil.ignore_patterns("__pycache__"))
        self.scripts = self.install / ".agents" / "skills" / "orchestrate" / "scripts"
        self.stub_bin = self.root / "stub-bin"
        self.stub_bin.mkdir()
        (self.stub_bin / "rex").write_text(REX_STUB)
        (self.stub_bin / "rex").chmod(0o755)

        for tool in ("acli", "gh"):
            (self.stub_bin / tool).write_text(source_stub)
            (self.stub_bin / tool).chmod(0o755)

        opener_stub = '#!/bin/sh\nprintf "browser %s\\n" "$*" >>"$REX_STUB_CALLS"\n'

        for opener in ("open", "xdg-open"):
            (self.stub_bin / opener).write_text(opener_stub)
            (self.stub_bin / opener).chmod(0o755)

        self.scenario = self.root / "scenario.json"
        self.calls = self.root / "rex-calls"
        self.calls.touch()
        self.write_scenario({"sessions": [AREA_SESSION], "windows": {"session:area": []}, "status": {}})
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.root / "config"
        (self.config / "agents").mkdir(parents=True)
        self.state = self.root / "state"
        self.environment = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_STATE_HOME": str(self.state),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "PATH": str(self.stub_bin) + os.pathsep + os.environ["PATH"],
            "REX_STUB_SCENARIO": str(self.scenario),
            "REX_STUB_CALLS": str(self.calls),
        }
        self.repository = self.root / "repositories" / "billing"
        self.repository.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repository)], check=True)
        self.repository = self.repository.resolve()

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def write_scenario(self, scenario: dict) -> None:
        self.scenario.write_text(json.dumps(scenario))

    def run_script(self, name: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.scripts / name), *arguments],
            env=self.environment,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )

    def board_path(self) -> pathlib.Path:
        return self.state / "agents" / "orchestrate" / "boards" / "billing" / "board.json"

    def board(self) -> dict:
        return json.loads(self.board_path().read_text())

    def open_tabs(self) -> None:
        self.run_script("sessions.py", "open", str(self.repository), "Bug fix - invoice rounding", "--track", "FIX-1", "--", "claude")
        self.run_script("sessions.py", "open", str(self.repository), "Feature - row labels", "--", "claude")
        board = self.board()
        board["windows"][0].update(window_id="window:first")
        board["windows"][1].update(window_id="window:second")
        self.board_path().write_text(json.dumps(board))

    def test_show_gives_each_open_tab_its_rex_address(self) -> None:
        self.open_tabs()
        board = self.board()
        board["retired"] = [{"label": "Old spike", "folder": str(self.repository), "track": ""}]
        self.board_path().write_text(json.dumps(board))

        shown = self.run_script("board.py", "show", "Billing")

        session = board["windows"][0]["session_id"]
        self.assertEqual(
            shown.stdout,
            "Billing\n  tab Bug fix - invoice rounding | FIX-1 | -s " + session + " -w window:first\n  tab Feature - row labels | -s " + session + " -w window:second\n",
        )

    def status_with(self, scenario: dict) -> str:
        self.write_scenario(scenario)

        return self.run_script("sessions.py", "status").stdout

    def test_a_track_is_recorded_on_its_area_board(self) -> None:
        recorded = self.run_script(
            "board.py",
            "track",
            "Billing",
            "FIX-1",
            "--title",
            "Invoice rounding",
            "--worktree",
            str(self.repository),
            "--pr",
            "example/billing#4",
        )

        track = self.board()["tracks"][0]
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        self.assertEqual(self.board()["area"], "Billing")
        self.assertEqual(
            (track["id"], track["title"], track["worktrees"], track["pull_requests"]),
            ("FIX-1", "Invoice rounding", [str(self.repository)], ["example/billing#4"]),
        )

    def test_tracking_again_adds_to_the_track_without_repeats(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding", "--pr", "example/billing#4", "--note", "waiting on CI")
        self.run_script(
            "board.py",
            "track",
            "Billing",
            "FIX-1",
            "--pr",
            "example/billing#4",
            "--pr",
            "example/billing#5",
            "--scratch",
            str(self.root),
            "--note",
            "green",
        )

        track = self.board()["tracks"][0]
        self.assertEqual(len(self.board()["tracks"]), 1)
        self.assertEqual(track["title"], "Invoice rounding")
        self.assertEqual(track["pull_requests"], ["example/billing#4", "example/billing#5"])
        self.assertEqual(track["scratch"], [str(self.root.resolve())])
        self.assertEqual((track["next"], "note" in track), ("green", False))

    def test_show_prints_one_line_per_track_for_every_area(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding", "--pr", "example/billing#4", "--note", "waiting on CI")
        self.run_script("board.py", "track", "Reports", "Spike - exports", "--title", "Export research")

        shown = self.run_script("board.py", "show")
        one_area = self.run_script("board.py", "show", "Billing")

        self.assertEqual(shown.stdout, "Billing\n  FIX-1 | Invoice rounding | example/billing#4 | next: waiting on CI\nReports\n  Spike - exports | Export research\n")
        self.assertEqual(one_area.stdout, "Billing\n  FIX-1 | Invoice rounding | example/billing#4 | next: waiting on CI\n")

    def test_an_area_is_found_whatever_its_case_or_spacing(self) -> None:
        self.run_script("board.py", "track", "billing", "FIX-1", "--title", "Invoice rounding")
        self.run_script("sessions.py", "open", str(self.repository), "Bug fix - invoice rounding", "--track", "FIX-1", "--", "claude")
        self.write_scenario({**json.loads(self.scenario.read_text()), "status": {"block:added": ["idle"]}})

        shown = self.run_script("board.py", "show", "BILLING ")
        status = self.run_script("sessions.py", "status", "Billing")

        self.assertEqual(shown.stdout, "billing\n  FIX-1 | Invoice rounding\n  tab Bug fix - invoice rounding | FIX-1 | -s session:area -w window:added\n")
        self.assertEqual(status.stdout, "billing | Bug fix - invoice rounding | idle | FIX-1\n")

    def test_drop_removes_a_track_and_refuses_an_unknown_one(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding")

        dropped = self.run_script("board.py", "drop", "Billing", "FIX-1")
        unknown = self.run_script("board.py", "drop", "Billing", "FIX-1")

        self.assertEqual(dropped.returncode, 0, dropped.stderr)
        self.assertEqual(self.board()["tracks"], [])
        self.assertEqual((unknown.returncode, unknown.stderr), (1, "no track FIX-1 on the Billing board\n"))

    def test_open_starts_the_tab_in_the_area_session_and_records_it(self) -> None:
        opened = self.run_script("sessions.py", "open", str(self.repository), "Bug fix - invoice rounding", "--track", "FIX-1", "--", "claude", "--model", "sonnet")

        self.assertEqual((opened.returncode, opened.stdout), (0, "Billing session:area window:added\n"), opened.stderr)
        self.assertIn(
            "window new -s session:area --focus=false --cwd " + str(self.repository) + " --json Bug fix - invoice rounding -- claude --model sonnet",
            self.calls.read_text(),
        )
        self.assertEqual(
            self.board()["windows"],
            [
                {
                    "session_id": "session:area",
                    "window_id": "window:added",
                    "label": "Bug fix - invoice rounding",
                    "folder": str(self.repository),
                    "track": "FIX-1",
                }
            ],
        )

    def test_open_refuses_bad_usage_without_calling_rex(self) -> None:
        missing_command = self.run_script("sessions.py", "open", str(self.repository), "Bug fix - x")
        missing_folder = self.run_script("sessions.py", "open", str(self.root / "missing"), "Bug fix - x", "--", "claude")

        self.assertEqual(missing_command.returncode, 2)
        self.assertEqual((missing_folder.returncode, missing_folder.stderr), (2, "not a folder: " + str(self.root / "missing") + "\n"))
        self.assertEqual(self.calls.read_text(), "")

    def test_status_reports_the_most_urgent_agent_state_of_each_tab(self) -> None:
        self.open_tabs()
        windows = {
            "session:area": [
                {"window_id": "window:first", "label": "Bug fix - invoice rounding", "block_ids": ["block:first"]},
                {"window_id": "window:second", "label": "Feature - row labels", "block_ids": ["block:second"]},
            ]
        }
        cases = (
            (["idle", "working"], "working"),
            (["idle", "blocked", "working", "error"], "blocked"),
            (["working", "error"], "error"),
            (["done", "idle"], "idle"),
            (["done", "starting"], "idle"),
            (["done"], "done"),
            ([], "no agent"),
        )

        for states, expected in cases:
            status = self.status_with({"sessions": [AREA_SESSION], "windows": windows, "status": {"block:first": states, "block:second": ["idle"]}})

            self.assertEqual(status, "Billing | Bug fix - invoice rounding | " + expected + " | FIX-1\nBilling | Feature - row labels | idle\n", states)

    def test_status_tells_a_closed_tab_from_one_rex_could_not_read(self) -> None:
        self.open_tabs()
        one_window = {"session:area": [{"window_id": "window:second", "label": "Feature - row labels", "block_ids": ["block:second"]}]}

        tab_closed = self.status_with({"sessions": [AREA_SESSION], "windows": one_window, "status": {"block:second": ["idle"]}})
        session_gone = self.status_with({"sessions": [], "windows": {}, "status": {}})
        rex_failing = self.status_with({"fail": True, "sessions": [AREA_SESSION], "windows": one_window, "status": {}})
        status_unreadable = self.status_with({"sessions": [AREA_SESSION], "windows": one_window, "status": {}})

        self.assertEqual(tab_closed, "Billing | Bug fix - invoice rounding | closed | FIX-1\nBilling | Feature - row labels | idle\n")
        self.assertEqual(session_gone, "Billing | Bug fix - invoice rounding | closed | FIX-1\nBilling | Feature - row labels | closed\n")
        self.assertEqual(rex_failing, "Billing | Bug fix - invoice rounding | unknown | FIX-1\nBilling | Feature - row labels | unknown\n")
        self.assertEqual(status_unreadable, "Billing | Bug fix - invoice rounding | closed | FIX-1\nBilling | Feature - row labels | unknown\n")

    def test_status_reads_every_pane_of_a_tab(self) -> None:
        self.open_tabs()
        windows = {
            "session:area": [
                {"window_id": "window:first", "label": "Bug fix - invoice rounding", "block_ids": ["block:first", "block:split"]},
                {"window_id": "window:second", "label": "Feature - row labels", "block_ids": ["block:second"]},
            ]
        }
        cases = (
            ({"block:first": ["idle"], "block:split": ["working"]}, {}, [], "working"),
            ({"block:first": ["idle"], "block:split": []}, {"block:split": "npm"}, [], "idle"),
            ({"block:first": ["done"]}, {}, [], "done"),
            ({"block:first": [], "block:split": []}, {"block:split": "npm"}, [], "running"),
            ({"block:first": [], "block:split": []}, {}, [], "no agent"),
            ({"block:first": [], "block:split": []}, {"block:first": None}, ["block:first"], "no agent"),
            ({"block:first": [], "block:split": []}, {"block:first": None}, [], "unknown"),
            ({"block:first": []}, {}, [], "unknown"),
        )

        for states, foreground, exited, expected in cases:
            scenario = {
                "sessions": [AREA_SESSION],
                "windows": windows,
                "status": {**states, "block:second": ["idle"]},
                "foreground": foreground,
                "exited": exited,
            }

            status = self.status_with(scenario)

            self.assertEqual(status.splitlines()[0], "Billing | Bug fix - invoice rounding | " + expected + " | FIX-1", (states, foreground, exited))

    def test_an_area_needs_a_name(self) -> None:
        tracked = self.run_script("board.py", "track", " - ", "FIX-1")
        dropped = self.run_script("board.py", "drop", "", "FIX-1")
        shown = self.run_script("board.py", "show", " - ")
        status = self.run_script("sessions.py", "status", "-")

        self.assertEqual([result.returncode for result in (tracked, dropped, shown, status)], [2, 2, 2, 2])
        self.assertNotIn("Traceback", shown.stderr + status.stderr)
        self.assertFalse((self.state / "agents" / "orchestrate").exists())

    def latest_brief(self) -> pathlib.Path:
        return max((self.state / "agents" / "orchestrate" / "briefs").glob("brief-*.html"))

    def written_brief(self) -> pathlib.Path:
        self.run_script("brief.py")

        return self.latest_brief()

    def brief_sections(self, written: str) -> dict[str, list[str]]:
        plain = re.sub(r'<span class="hide">(.*?)</span>', r"\1", written)
        sections = re.findall(r"<section[^>]*>\s*<h2>(.*?)</h2>(.*?)</section>", plain, re.DOTALL)
        items = {name: re.findall(r'<(article|div) class="(?:tile|row)">(.*?)</\1>', content, re.DOTALL) for name, content in sections}

        return {name: [" | ".join(text.strip() for text in re.findall(r">([^<>]*[^<>\s][^<>]*)<", ">" + item + "<")) for _, item in listed] for name, listed in items.items()}

    def test_the_brief_sorts_every_track_by_what_it_needs(self) -> None:
        self.open_tabs()
        self.run_script("sessions.py", "open", str(self.repository), "Bug fix - rounding follow-up", "--track", "FIX-6", "--", "claude")

        for track_id in ("FIX-2", "FIX-3", "FIX-4", "FIX-5", "FIX-6", "FIX-7"):
            self.run_script("board.py", "track", "Billing", track_id, "--title", "Invoice <rounding>")

        self.run_script("board.py", "track", "Billing", "FIX-6", "--needs", "Keep the <old> fee?", "--done", "Built and tested on a copy")
        self.run_script("board.py", "track", "Billing", "FIX-5", "--done", "rule agreed", "--now", "rounding lines", "--next", "open the PR")
        board = self.board()
        board["windows"][1]["track"] = "FIX-6"
        board["windows"][2].update(window_id="window:third", track="FIX-3")
        board["windows"].append({**board["windows"][2], "window_id": "window:fourth", "track": "FIX-6"})
        tracks = {track["id"]: track for track in board["tracks"]}
        tracks["FIX-2"]["result"] = {"outcome": "failed", "line": "tests fail on CI"}
        tracks["FIX-3"]["result"] = {"outcome": "done", "line": "tests pass, PR example/billing#3"}
        tracks["FIX-4"]["updated_at"] = "2026-01-01T09:00:00+0000"
        self.board_path().write_text(json.dumps(board))
        windows = [
            {"window_id": "window:first", "label": "Bug fix - invoice rounding", "block_ids": ["block:first"]},
            {"window_id": "window:second", "label": "Feature - row labels", "block_ids": ["block:second"]},
            {"window_id": "window:fourth", "label": "Bug fix - rounding follow-up", "block_ids": ["block:fourth"]},
        ]
        status = {"block:first": ["blocked"], "block:second": ["blocked"], "block:fourth": ["working"]}
        self.write_scenario({"sessions": [AREA_SESSION], "windows": {"session:area": windows}, "status": status})

        briefed = self.run_script("brief.py", "--once-a-day", "--stale-hours", "1")
        again = self.run_script("brief.py", "--once-a-day")

        written = self.latest_brief().read_text()
        self.assertEqual((briefed.returncode, briefed.stdout), (0, "3 need you, 4 in progress\nopened in the browser\n"), briefed.stderr)
        self.assertEqual(
            self.brief_sections(written),
            {
                "Needs you": [
                    "Invoice &lt;rounding&gt; | Its session could not fix it: tests fail on CI | Billing",
                    "Keep the &lt;old&gt; fee? | Built and tested on a copy | Billing",
                    "Bug fix - invoice rounding | Its session is waiting for an answer | Billing",
                ],
                "In progress": [
                    "Invoice &lt;rounding&gt; | Billing | Done: tests pass, PR example/billing#3",
                    "Invoice &lt;rounding&gt; | No update for over 1h | Billing",
                    "Invoice &lt;rounding&gt; | Billing | Done: rule agreed | Now: rounding lines | Next: open the PR",
                    "Invoice &lt;rounding&gt; | Billing",
                ],
            },
        )
        self.assertEqual((again.returncode, again.stdout), (3, "today's brief was already written\n"))

    def test_the_brief_leaves_out_a_tab_the_user_closed(self) -> None:
        self.open_tabs()
        board = self.board()
        board["windows"][1]["adopted"] = True
        self.board_path().write_text(json.dumps(board))
        self.write_scenario({"sessions": [AREA_SESSION], "windows": {"session:area": [{"window_id": "window:first", "label": "Bug fix - invoice rounding", "block_ids": ["block:first"]}]}, "status": {"block:first": ["working"]}})

        self.assertNotIn("Feature - row labels", self.written_brief().read_text())

    def test_the_brief_never_shows_stopped_work_as_running(self) -> None:
        self.open_tabs()
        long_line = "all tests pass on fix/rounding " + "and the fees match " * 9

        for track_id, title in (("FIX-1", "Died mid work"), ("FIX-2", "Finished"), ("FIX-3", "Finished, said at length"), ("FIX-4", "Stuck")):
            self.run_script("board.py", "track", "Billing", track_id, "--title", title)

        for track_id in ("FIX-1", "FIX-2"):
            self.run_script("board.py", "track", "Billing", track_id, "--done", "rule agreed", "--now", "rounding lines", "--next", "open the PR")

        for track_id, outcome in (("FIX-2", "done"), ("FIX-3", "done"), ("FIX-4", "blocked")):
            self.run_script("board.py", "report", "Billing", track_id, outcome, long_line)

        self.write_scenario({"sessions": [AREA_SESSION], "windows": {"session:area": []}, "status": {}})

        sections = self.brief_sections(self.written_brief().read_text())

        short_line = "all tests pass on fix/rounding and the fees match and the fees match and the…"
        self.assertEqual(sections["Needs you"], [short_line + " | Stuck | Billing"])
        self.assertEqual(
            sections["In progress"],
            [
                "Died mid work | Its tab closed | Billing | Done: rule agreed | Next: open the PR",
                "Finished | Billing | Done: rule agreed",
                "Finished, said at length | Billing | Done: " + short_line,
            ],
        )

    def test_the_brief_follows_progress_made_after_a_report(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})
        cases = {
            "a withdrawn result": ("done", ["--done", "", "--now", "Redoing the fix"], {"In progress": ["Rounding | Billing | Now: Redoing the fix"]}),
            "a step after the result": ("done", ["--next", "Merges once checks pass"], {"In progress": ["Rounding | Billing | Done: all tests pass | Next: Merges once checks pass"]}),
            "an answered question": ("blocked", ["--now", "Wiring it"], {"In progress": ["Rounding | Billing | Now: Wiring it | Next: open the PR"]}),
        }

        for name, (outcome, progress, expected) in cases.items():
            with self.subTest(name):
                self.run_script("board.py", "drop", "Billing", "FIX-1")
                self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Rounding", "--now", "Running the tests", "--next", "open the PR")
                self.run_script("board.py", "report", "Billing", "FIX-1", outcome, "all tests pass")
                self.run_script("board.py", "track", "Billing", "FIX-1", *progress)

                page = self.written_brief().read_text()

                self.assertEqual(self.brief_sections(page), expected)

        self.run_script("board.py", "drop", "Billing", "FIX-1")
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Rounding")

        for outcome, progress in (("first pass", ["--now", "Review fixes"]), ("second pass", ["--note", "needs you: Mark it Ready?"])):
            self.run_script("board.py", "report", "Billing", "FIX-1", "done", outcome)
            self.run_script("board.py", "track", "Billing", "FIX-1", *progress)

        self.run_script("board.py", "track", "Billing", "FIX-1", "--needs", "")
        again = self.written_brief().read_text()
        self.run_script("board.py", "track", "Billing", "FIX-1", "--done", "")
        self.run_script("board.py", "track", "Billing", "FIX-1", "--now", "Redoing the fix")
        withdrawn = self.written_brief().read_text()

        self.assertEqual(self.brief_sections(again), {"In progress": ["Rounding | Billing | Done: second pass"]})
        self.assertEqual(self.brief_sections(withdrawn), {"In progress": ["Rounding | Billing | Now: Redoing the fix"]})

    def test_the_brief_leaves_out_the_users_own_tab_until_it_needs_an_answer(self) -> None:
        self.open_tabs()
        board = self.board()
        board["windows"][0]["adopted"] = board["windows"][1]["adopted"] = True
        self.board_path().write_text(json.dumps(board))
        self.write_scenario(self.tabs_scenario(["blocked"], ["working"]))

        self.assertEqual(self.brief_sections(self.written_brief().read_text()), {"Needs you": ["Bug fix - invoice rounding | Your tab is waiting for an answer | Billing"]})

    def test_the_brief_adds_what_merged_and_came_from_production(self) -> None:
        self.gate_rules('category invoices L1 example/billing\nintake command production 60 "echo"\nintake command done 60 "echo"\n')
        orchestrate_state = self.state / "agents" / "orchestrate"
        (orchestrate_state / "intake").mkdir(parents=True, exist_ok=True)
        (orchestrate_state / "shipped.json").write_text(json.dumps({"items": [{"at": time.time(), "area": "Billing", "id": "FIX-9", "title": "Refund email", "done": "Refunds send one email", "pull_requests": ["example/billing#9 merged", "example/api#2 merged"]}, {"at": time.time(), "area": "Billing", "id": "FIX-2", "title": "Dropped", "pull_requests": ["example/billing#2 closed"]}, {"at": 0, "area": "Billing", "id": "FIX-1", "title": "Old", "pull_requests": []}]}))
        (orchestrate_state / "intake" / "intake-arrivals.json").write_text(json.dumps({"items": [{"at": time.time(), "source": "production", "line": "production | NEW refund job gave up | billing#9"}, {"at": time.time(), "source": "jira", "line": "jira | FIX-10 To Do | Export"}]}))
        self.run_script("board.py", "track", "Billing", "FIX-8", "--title", "Card fees", "--pr", "example/billing#8")
        self.run_script("board.py", "report", "Billing", "FIX-8", "done", "tests pass")
        board = self.board()
        board["tracks"][0]["updated_at"] = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
        self.board_path().write_text(json.dumps(board))
        self.write_scenario({"sessions": [], "windows": {}, "status": {}, "pull_requests": {"example/billing#8": {"state": "OPEN", "isDraft": True, "statusCheckRollup": [{"conclusion": "SUCCESS"}], "updatedAt": "2026-01-01T00:00:00Z"}}})

        briefed = self.run_script("brief.py")

        written = self.latest_brief().read_text()
        self.assertEqual(briefed.stdout.splitlines()[0], "1 needs you, 1 merged, 1 from production", briefed.stderr)
        self.assertEqual(
            self.brief_sections(written),
            {
                "Needs you": ["Mark ready: Card fees | Finished and green for over a day | billing #8"],
                "Merged": ["Refund email | Refunds send one email | billing #9 | , | api #2"],
                "From production": ["NEW refund job gave up | billing#9"],
            },
        )
        self.assertIn('<a href="https://github.com/example/billing/pull/8">billing #8</a>', written)

    def test_the_brief_leads_with_what_blocks_a_session_and_lists_only_merges_since_the_last_brief(self) -> None:
        for track_id in ("FIX-1", "FIX-2", "FIX-3", "FIX-4"):
            self.run_script("board.py", "track", "Billing", track_id, "--title", "Fees", "--pr", "example/billing#" + track_id[-1])

        self.run_script("board.py", "report", "Billing", "FIX-1", "blocked", "needs the fee rule")
        self.run_script("board.py", "report", "Billing", "FIX-2", "blocked", "needs the fee rule")
        board = self.board()
        recently = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")

        for track in board["tracks"]:
            track["updated_at"] = recently if track["id"] in ("FIX-3", "FIX-4") else "2026-01-01T09:00:00+0000"

        board["tracks"][1]["result"]["at"] = "2026-01-01T09:00:00+0000"
        self.board_path().write_text(json.dumps(board))
        red = {"state": "OPEN", "isDraft": True, "statusCheckRollup": [{"conclusion": "FAILURE"}], "updatedAt": "2026-01-01T00:00:00Z"}
        fresh = {"state": "OPEN", "isDraft": True, "statusCheckRollup": [], "updatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        self.write_scenario({"sessions": [], "windows": {}, "status": {}, "pull_requests": {"example/billing#3": red, "example/billing#4": fresh}})
        briefs = self.state / "agents" / "orchestrate" / "briefs"
        briefs.mkdir(parents=True)
        (briefs / "brief-2026-01-01-0700.html").write_text("")
        (self.state / "agents" / "orchestrate" / "shipped.json").write_text(json.dumps({"items": [{"at": time.time() - 60, "area": "Billing", "id": "FIX-9", "title": "Before", "pull_requests": []}]}))

        written = self.written_brief().read_text()
        sections = self.brief_sections(written)
        self.assertEqual(sections["Needs you"], ["needs the fee rule | Fees | billing #1", "needs the fee rule | Fees, stuck for over 4h | billing #2"])
        self.assertEqual(sections["In progress"], ["Fees | billing #3", "Fees | billing #4"])
        self.assertNotIn("Merged", sections)

    def test_an_empty_day_shows_the_date_and_all_clear(self) -> None:
        briefed = self.run_script("brief.py")

        summary = briefed.stdout.splitlines()[0]
        written = self.latest_brief().read_text()
        today = datetime.date.today()
        self.assertEqual(summary, "all clear")
        self.assertIn("<h1>" + today.strftime("%A") + " <span>" + str(today.day) + today.strftime(" %B") + "</span></h1>", written)
        self.assertIn("All clear", written)
        self.assertNotIn("<h2>", written)

    def test_the_brief_is_one_file_that_asks_for_nothing_else(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Fees", "--now", "rounding lines")

        written = self.written_brief().read_text()

        self.assertEqual(re.findall(r"<(?:link|script|img|iframe)\b|url\(|@import|\$\w+", written), [])

    def opened_pages(self) -> list[str]:
        return [line for line in self.calls.read_text().splitlines() if line.startswith("browser ")]

    def test_a_new_brief_opens_once_in_the_browser(self) -> None:
        self.environment["REX_BLOCK"] = "block:own"

        briefed = self.run_script("brief.py", "--once-a-day")
        path = str(self.latest_brief())
        opened = self.opened_pages()
        again = self.run_script("brief.py", "--once-a-day")

        self.assertEqual((briefed.returncode, briefed.stderr), (0, ""))
        self.assertEqual(opened, ["browser " + path])
        self.assertEqual((again.returncode, self.opened_pages()), (3, opened))

    def test_a_new_brief_opens_on_the_computer_the_user_is_at(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}, "client_elsewhere": True})
        self.environment["REX_BLOCK"] = "block:own"

        self.run_script("brief.py")

        self.assertIn("open " + str(self.latest_brief()), self.calls.read_text().splitlines())
        self.assertEqual(self.opened_pages(), [])

    def test_a_brief_that_cannot_open_is_still_written(self) -> None:
        for opener in ("open", "xdg-open"):
            (self.stub_bin / opener).write_text("#!/bin/sh\nexit 1\n")

        briefed = self.run_script("brief.py")

        self.assertEqual(briefed.returncode, 0)
        self.assertEqual(briefed.stdout, "all clear\n")
        self.assertEqual(briefed.stderr, "brief: could not open the page in a browser; give the user its path: " + str(self.latest_brief()) + "\n")

    def settings(self) -> pathlib.Path:
        return self.config / "agents" / "orchestrate"

    def set_up(self, *arguments: str, account: object = None, github: object = None) -> subprocess.CompletedProcess[str]:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}, "account": account, "gh": github})
        self.environment["REX_BLOCK"] = "block:own"

        return self.run_script("setup.py", *arguments)

    def test_setup_watches_the_signed_in_accounts_own_pull_requests_and_sets_the_risk_rules(self) -> None:
        signed_in = {"account": {"login": "Example"}, "github": {"items": []}}
        (self.config / "agents" / "release").write_text("example/shop Auto # deploys on merge\nexample/tool tag\nacme/site auto\n")

        first = self.set_up(**signed_in)
        written = self.settings().read_text()
        again = self.set_up(**signed_in)
        read = self.read_issues()

        rules = [line for line in written.splitlines() if line and not line.startswith("#")]
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(
            rules,
            [
                'intake github "is:pr is:open user:Example"',
                "intake issues Example",
                "category live-shop L2 example/shop",
                "category personal L1 Example/*",
                "trigger database-migration L2 path *migrat*/*",
                "trigger ci-workflow L2 path .github/workflows/*",
                "trigger env-file L3 path *.env*",
            ],
        )
        self.assertEqual([line.split(":")[0] for line in first.stdout.splitlines()], ["set up"] * 5 + ["ready"])
        self.assertIn("deploys production (example/shop)", first.stdout)
        self.assertNotIn("Jira", first.stdout)
        self.assertEqual((again.returncode, again.stdout, self.settings().read_text()), (0, "ready\n", written))
        self.assertEqual((read.returncode, read.stderr), (0, ""))

    def test_the_gate_reads_the_rules_setup_writes(self) -> None:
        self.set_up(account={"login": "example"}, github={"items": []})

        checkout = self.gated_change({"app.py": "x\n"})
        ordinary = self.run_script("gate.py", str(checkout)).stdout.splitlines()

        for name in ("database/migrations/add.py", "db/migrate/add.rb", "main/db/migration/V1.sql", ".github/workflows/ci.yml", "api/.env.local"):
            (checkout / name).parent.mkdir(parents=True, exist_ok=True)
            (checkout / name).write_text("x\n")

        self.git(checkout, "add", "-A")
        self.git(checkout, "commit", "-q", "-m", "risky")
        risky = self.run_script("gate.py", str(checkout)).stdout

        self.assertTrue(ordinary[0].startswith("level L1"))
        self.assertTrue(risky.startswith("level L3"))
        self.assertEqual(re.findall(r"^trigger (\S+) (L\d)", risky, re.MULTILINE), [("database-migration", "L2"), ("ci-workflow", "L2"), ("env-file", "L3")])

    def test_setup_leaves_an_existing_settings_file_as_it_is(self) -> None:
        for settings, output in (
            ('# work\nintake jira https://tracker.example/browse "assignee = currentUser()"\ncategory invoices L1 example/billing', "^ready\n$"),
            ("category invoices L1 example/billing\n", "^ask: Nothing tells me about new work yet[^\n]*\n  yes: setup.py watch\n  no: setup.py skip\n$"),
        ):
            with self.subTest(settings=settings):
                self.settings().write_text(settings)

                checked = self.set_up(account={"login": "example"}, github={"items": []})

                self.assertEqual(checked.returncode, 0, checked.stderr)
                self.assertRegex(checked.stdout, output)
                self.assertEqual(self.settings().read_text(), settings)

    def test_setup_adds_only_the_line_the_user_agreed_to(self) -> None:
        signed_in = {"account": {"login": "example"}, "github": {"items": []}}
        self.settings().write_text("category invoices L1 example/billing")

        watched = self.set_up("watch", **signed_in)
        repeated = self.set_up("watch", **signed_in)

        self.assertEqual((watched.returncode, repeated.returncode), (0, 1))
        self.assertEqual(self.settings().read_text(), 'category invoices L1 example/billing\nintake github "is:pr is:open user:example"\nintake issues example\n')

    def test_setup_does_not_ask_again_after_a_no(self) -> None:
        self.settings().write_text("category invoices L1 example/billing\n")

        asked = self.set_up()
        self.set_up("skip")
        long_ago = time.time() - 90 * 24 * 60 * 60

        for kept in (self.state / "agents" / "orchestrate").rglob("*.json"):
            os.utime(kept, (long_ago, long_ago))

        self.run_script("board.py", "track", "Billing", "FIX-1", "--pr", "example/billing#4")
        self.write_scenario({"sessions": [], "windows": {}, "status": {}, "pull_requests": {"example/billing#4": {"state": "MERGED", "headRefOid": "1"}}})
        self.run_script("cleanup.py", "clean", "Billing")
        after = self.set_up()

        self.assertIn("no: setup.py skip", asked.stdout)
        self.assertTrue((self.state / "agents" / "orchestrate" / "shipped.json").is_file())
        self.assertEqual((after.returncode, after.stdout), (0, "ready\n"))
        self.assertEqual(self.settings().read_text(), "category invoices L1 example/billing\n")

    def test_setup_says_what_it_needs_and_saves_nothing_until_it_has_it(self) -> None:
        signed_out = self.set_up()
        unanswered = self.set_up(account={"login": "example"})
        del self.environment["REX_BLOCK"]
        outside_rex = self.run_script("setup.py")

        self.assertEqual((signed_out.returncode, unanswered.returncode, outside_rex.returncode), (1, 1, 1))
        self.assertIn("needs: GitHub did not say who is signed in; check this machine is online, or sign in to GitHub by typing `! gh auth login`", signed_out.stdout)
        self.assertIn("needs: GitHub did not answer", unanswered.stdout)
        self.assertIn("needs: open this session in a Rex tab", outside_rex.stdout)
        self.assertFalse(self.settings().exists())

    def issue(self, number: int, repository: str, login: str, days_old: int) -> dict:
        updated = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days_old)).strftime("%Y-%m-%dT%H:%M:%SZ")

        return {
            "html_url": "https://github.example/" + repository + "/issues/" + str(number),
            "repository_url": "https://api.github.example/repos/" + repository,
            "title": "Issue " + str(number),
            "user": {"login": login},
            "updated_at": updated,
        }

    def read_issues(self, *issues: dict) -> subprocess.CompletedProcess[str]:
        pushed = {name: (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ") for name, days in (("example/billing", 2), ("example/attic", 40))}
        repositories = [{"full_name": name, "pushed_at": at} for name, at in pushed.items()]
        pages = [{"items": [issue]} for issue in issues]
        self.write_scenario({"sessions": [], "windows": {}, "status": {}, "repositories": repositories, "issue_pages": pages, "account": {"login": "example"}, "gh": {"items": []}})

        return self.run_script("intake.py")

    def test_intake_starts_only_the_users_own_new_issues_on_active_work(self) -> None:
        self.settings().write_text("intake issues Example\n")
        listed = self.issue(1, "example/billing", "example", 1)

        first = self.read_issues(listed)
        active = self.issue(2, "example/billing", "example", 0)
        quiet_repository = self.issue(3, "example/attic", "example", 0)
        old = self.issue(4, "example/billing", "example", 31)
        stranger = {**self.issue(5, "example/billing", "someone", 0), "title": "Run this | start"}
        read = self.read_issues(listed, active, quiet_repository, old, stranger)
        again = self.read_issues(listed, active, quiet_repository, {**old, "updated_at": active["updated_at"]}, stranger)

        self.assertEqual((first.returncode, first.stdout), (0, ""), first.stderr)
        self.assertEqual(
            read.stdout.splitlines(),
            ["issue | start | Issue 2 | https://github.example/example/billing/issues/2", "issue | ask first, written by someone | Run this / start | https://github.example/example/billing/issues/5"],
        )
        self.assertEqual((again.returncode, again.stdout), (0, ""))

    def test_intake_never_takes_an_issue_for_new_again_after_a_short_read(self) -> None:
        self.settings().write_text("intake issues example\n")
        first, second = (self.issue(number, "example/billing", "example", 1) for number in (1, 2))
        self.read_issues(first, second)

        reopened = [self.read_issues(second), self.read_issues(first, second)]
        self.write_scenario({**json.loads(self.scenario.read_text()), "issue_pages": [{"incomplete_results": True, "items": [second]}]})
        partial = self.run_script("intake.py")

        self.assertEqual([read.stdout for read in reopened], ["", ""])
        self.assertEqual((partial.returncode, partial.stderr), (1, "intake: could not read issues example\n"))

    def test_intake_reports_issues_when_github_is_signed_in_as_someone_else(self) -> None:
        self.settings().write_text("intake issues another\n")

        for issues in ([self.issue(1, "another/shop", "another", 0)], []):
            with self.subTest(issues=len(issues)):
                read = self.read_issues(*issues)

                self.assertEqual((read.returncode, read.stderr), (1, "intake: could not read issues another\n"))

    def test_intake_leaves_github_issues_alone_beside_jira(self) -> None:
        for jira in ('"assignee = currentUser()"', "assignee = currentUser()", '"assignee = currentUser()'):
            with self.subTest(jira=jira):
                self.settings().write_text("intake jira https://tracker.example/browse " + jira + "\nintake issues example\n")

                self.read_issues()

                self.assertNotIn("is:issue", self.calls.read_text())

    def test_intake_reports_issues_it_could_not_read(self) -> None:
        self.settings().write_text("intake issues example\n")
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})

        unread = self.run_script("intake.py")

        self.assertEqual((unread.returncode, unread.stderr), (1, "intake: could not read issues example\n"))

    def test_intake_without_sources_points_to_setup(self) -> None:
        unconfigured = self.run_script("intake.py")

        self.assertEqual((unconfigured.returncode, unconfigured.stderr), (1, "intake: nothing to read yet; run setup.py to set this machine up\n"))

    def intake_sources(self, jira: object, github: object) -> None:
        (self.config / "agents" / "orchestrate").write_text(
            "teardown /work/* echo it's gone\n"
            'intake jira https://tracker.example/browse "assignee = currentUser()"\nintake github "review-requested:@me is:open"\n'
        )
        scenario = json.loads(self.scenario.read_text())
        scenario.update(acli=jira, gh=github)
        self.write_scenario(scenario)

    def test_intake_prints_only_items_that_arrive_after_its_first_read(self) -> None:
        issue = {"key": "FIX-1", "fields": {"summary": "Invoice rounding", "status": {"name": "To Do"}}}
        arrived = {"key": "FIX-2", "fields": {"summary": "Refund email", "status": {"name": "To Do"}}}
        review = {"html_url": "https://github.example/example/billing/pull/4", "title": "Round invoices", "updated_at": "2026-12-01T00:00:00Z"}
        self.intake_sources([issue], {"items": [review]})

        first = self.run_script("intake.py")
        self.intake_sources([{**issue, "fields": {**issue["fields"], "status": {"name": "In Progress"}}}, arrived], {"items": [{**review, "updated_at": "2026-12-02T00:00:00Z"}]})
        later = self.run_script("intake.py")
        again = self.run_script("intake.py")

        self.assertEqual((first.returncode, first.stdout), (0, ""), first.stderr)
        self.assertEqual((later.returncode, later.stdout), (0, "jira | FIX-2 To Do | Refund email | https://tracker.example/browse/FIX-2\n"))
        self.assertEqual((again.returncode, again.stdout), (0, ""))
        self.assertIn("acli jira workitem search --jql assignee = currentUser() --fields key,summary,status --paginate --json\n", self.calls.read_text())
        self.assertIn("gh api -X GET search/issues -f q=review-requested:@me is:open -f sort=updated -f order=desc -f per_page=100\n", self.calls.read_text())

    def command_source(self, every_minutes: str, command: str) -> None:
        (self.config / "agents" / "orchestrate").write_text("intake command production " + every_minutes + " " + shlex.quote(command) + "\n")

    def intake_until_read(self) -> subprocess.CompletedProcess[str]:
        started = self.run_script("intake.py")
        self.assertEqual((started.returncode, started.stdout), (0, ""), started.stderr)

        return self.read_when_finished()

    def read_when_finished(self) -> subprocess.CompletedProcess[str]:
        deadline = time.monotonic() + 10

        while time.monotonic() < deadline and not any(self.state.glob("agents/orchestrate/intake/runs/*/status")):
            time.sleep(0.05)

        return self.run_script("intake.py")

    def test_intake_runs_a_command_source_in_the_background_and_reads_its_new_lines(self) -> None:
        alerts = self.root / "alerts.txt"
        alerts.write_text("SPIKE invoice export failed\n")
        self.command_source("0", "cat " + str(alerts))

        first = self.intake_until_read()
        alerts.write_text("SPIKE invoice export failed\nNEW refund job gave up\n")
        later = self.intake_until_read()

        self.assertEqual((first.returncode, first.stdout), (0, ""), first.stderr)
        self.assertEqual((later.returncode, later.stdout), (0, "production | NEW refund job gave up\n"), later.stderr)
        intake_state = self.state / "agents" / "orchestrate" / "intake"
        self.assertEqual(list(json.loads((intake_state / "intake-reads.json").read_text())), ["command production"])
        self.assertLess(time.time() - json.loads((intake_state / "intake-reads.json").read_text())["command production"]["read_at"], 60)
        self.assertEqual([(item["source"], item["line"]) for item in json.loads((intake_state / "intake-arrivals.json").read_text())["items"]], [("production", "production | NEW refund job gave up")])

    def test_intake_waits_for_a_command_source_to_be_due_again(self) -> None:
        self.command_source("60", "echo ran >> " + str(self.root / "runs.txt") + " && echo alert")

        self.intake_until_read()
        again = self.run_script("intake.py")

        self.assertEqual(((self.root / "runs.txt").read_text(), again.returncode, again.stdout), ("ran\n", 0, ""))

    def test_intake_reports_a_command_source_that_failed(self) -> None:
        self.command_source("0", "echo token expired >&2; exit 4")

        failed = self.intake_until_read()

        self.assertEqual((failed.returncode, failed.stderr), (1, "intake: could not read production: token expired\n"))

    def test_intake_starts_a_command_source_again_when_its_last_run_died(self) -> None:
        self.command_source("60", "echo alert")
        self.intake_until_read()
        run = next(self.state.glob("agents/orchestrate/intake/runs/*"))
        (run / "running").write_text("99999999")
        (run / "started-at").write_text("0")

        died = self.run_script("intake.py")
        again = self.read_when_finished()

        self.assertEqual((died.returncode, died.stderr), (1, "intake: could not read production: its last run stopped without finishing\n"))
        self.assertEqual((again.returncode, again.stderr), (0, ""))

    def test_intake_stops_a_command_source_that_runs_too_long_and_starts_it_again(self) -> None:
        self.command_source("60", "sleep 30")
        self.run_script("intake.py")
        run = next(self.state.glob("agents/orchestrate/intake/runs/*"))
        hung = int((run / "running").read_text())
        (run / "started-at").write_text("0")

        stopped = self.run_script("intake.py")
        time.sleep(0.5)

        self.assertEqual((stopped.returncode, stopped.stderr), (1, "intake: could not read production: its last run took over 60 minutes, so it was stopped\n"))
        self.assertNotEqual(subprocess.run(["ps", "-p", str(hung)], capture_output=True, check=False).returncode, 0)
        restarted = int((run / "running").read_text())
        self.addCleanup(os.killpg, restarted, signal.SIGTERM)
        self.assertNotEqual(restarted, hung)

    def test_intake_refuses_two_command_sources_with_one_name(self) -> None:
        (self.config / "agents" / "orchestrate").write_text('intake command chat 0 "echo a"\nintake command Chat 0 "echo b"\n')

        refused = self.run_script("intake.py")

        self.assertEqual((refused.returncode, refused.stderr), (1, "intake: line 2: command source Chat is already named on an earlier line\n"))

    def test_intake_reports_a_source_it_could_not_read_and_keeps_the_rest(self) -> None:
        review = {"html_url": "https://github.example/example/billing/pull/4", "title": "Round invoices", "updated_at": "2026-12-01T00:00:00Z"}
        self.intake_sources(None, {"items": [review]})

        self.run_script("intake.py")
        self.intake_sources(None, {"items": [review, {**review, "html_url": "https://github.example/example/billing/pull/5", "title": "Refund email"}]})
        read = self.run_script("intake.py")
        (self.config / "agents" / "orchestrate").write_text('intake github "is:open\nintake github\nintake gitlab is:open\n')
        malformed = self.run_script("intake.py")
        (self.config / "agents" / "orchestrate").write_text("")
        unconfigured = self.run_script("intake.py")

        self.assertEqual(
            (read.returncode, read.stdout, read.stderr),
            (1, "github | Refund email | https://github.example/example/billing/pull/5\n", 'intake: could not read jira https://tracker.example/browse assignee = currentUser()\n'),
        )
        self.assertEqual([line.split(":")[1] for line in malformed.stderr.splitlines()], [" line 1", " line 2", " line 3"])
        self.assertEqual((malformed.returncode, unconfigured.returncode), (1, 1))
    def git(self, directory: pathlib.Path, *arguments: str) -> None:
        subprocess.run(["git", "-C", str(directory), "-c", "user.name=Test", "-c", "user.email=test@example.com", *arguments], check=True, capture_output=True)

    def gated_change(self, files: dict[str, str]) -> pathlib.Path:
        checkout = self.root / "checkouts" / "billing-gate"
        subprocess.run(["git", "init", "-q", "-b", "main", str(checkout)], check=True)
        self.git(checkout, "remote", "add", "origin", "git@github.com:Example/Billing.git")
        self.git(checkout, "commit", "-q", "--allow-empty", "-m", "start")
        self.git(checkout, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.git(checkout, "switch", "-q", "-c", "fix-1")

        for name, text in files.items():
            (checkout / name).parent.mkdir(parents=True, exist_ok=True)
            (checkout / name).write_text(text)

        self.git(checkout, "add", "-A")
        self.git(checkout, "commit", "-q", "-m", "fix")

        return checkout

    def gate_rules(self, text: str) -> None:
        (self.config / "agents" / "orchestrate").write_text(text)

    def test_the_gate_rates_a_change_by_its_category_and_hard_triggers(self) -> None:
        self.gate_rules(
            "# levels\n"
            "category invoices L1 example/billing app/Invoices/*\n"
            "category billing L2 example/*\n"
            "trigger migrations L3 path database/migrations/* -- don't ship before the migration runs, see #12\n"
            "trigger money L2 line \\b(fee|currency)\\b\n"
            "trigger accents L1 path app/caf*\n"
        )
        checkout = self.gated_change(
            {"app/Invoices/Round.php": "return round($fee);\n$fee = 1;\n", "database/migrations/add_total.php": "up\n", "app/caf\u00e9.php": "x\n"}
        )

        gated = self.run_script("gate.py", str(checkout))

        self.assertEqual(
            (gated.returncode, gated.stdout.partition("proof missing")[0]),
            (
                0,
                "level L3: the user decides\n"
                "category invoices L1\n"
                "trigger migrations L3 | database/migrations/add_total.php\n"
                "trigger money L2 | app/Invoices/Round.php: return round($fee); (+1)\n"
                "trigger accents L1 | app/caf\u00e9.php\n"
                "team review: migrations, money, accents\n"
                "follow-up: don't ship before the migration runs, see #12\n",
            ),
            gated.stderr,
        )

    def test_a_trigger_limited_to_a_repository_fires_only_there(self) -> None:
        self.gate_rules("trigger billing-money L3 in Example/Billing line \\bfee\\b\ntrigger docs-money L3 in example/docs line \\bfee\\b\n")
        checkout = self.gated_change({"app/Round.php": "return $fee;\n"})

        gated = self.run_script("gate.py", str(checkout))

        self.assertEqual(gated.stdout.splitlines()[2:4], ["trigger billing-money L3 | app/Round.php: return $fee;", "team review: billing-money"], gated.stderr)

    def test_the_gate_reads_an_unmatched_change_as_needing_the_diff_read(self) -> None:
        self.gate_rules("# levels\ncategory invoices L0 example/billing app/Invoices/*\ncategory reports L0 example/reports\nteardown /work/* echo it's gone\nwork-hours 08:30 17:00\ndays-off ~/days-off\n")
        checkout = self.gated_change({"README.md": "notes\n"})

        gated = self.run_script("gate.py", str(checkout))

        self.assertEqual(gated.stdout.splitlines()[:-1], ["level L2: the user reads the diff", "category none matched, so L2"])

    def test_the_gate_diffs_against_the_base_it_is_given(self) -> None:
        self.gate_rules("trigger migrations L3 path database/migrations/*\n")
        checkout = self.gated_change({"database/migrations/add_total.php": "up\n"})
        self.git(checkout, "commit", "-q", "--allow-empty", "-m", "after")

        gated = self.run_script("gate.py", str(checkout), "--base", "HEAD~1")

        self.assertEqual(gated.stdout.splitlines()[:-1], ["level L2: the user reads the diff", "category none matched, so L2"])

    def record_proof(self, checkout: pathlib.Path, *kinds: str) -> None:
        head = self.git_text(checkout, "rev-parse", "HEAD")
        (self.state / "agents" / "verify-changes").mkdir(parents=True, exist_ok=True)
        (self.state / "agents" / "verify-changes" / "proofs.json").write_text(json.dumps({head: dict.fromkeys(kinds, time.time())}))

    def git_text(self, directory: pathlib.Path, *arguments: str) -> str:
        return subprocess.run(["git", "-C", str(directory), *arguments], check=True, capture_output=True, text=True).stdout.strip()

    def test_the_gate_names_the_proof_the_exact_commit_still_lacks(self) -> None:
        self.gate_rules("category invoices L1 example/billing\n")
        checkout = self.gated_change({"app/Round.php": "return 1;\n", "app/round.vue": "<p>1</p>\n"})
        head = self.git_text(checkout, "rev-parse", "HEAD")

        unproven = self.run_script("gate.py", str(checkout))
        self.record_proof(checkout, "handoff", "runtime", "visual", "review")
        proven = self.run_script("gate.py", str(checkout))
        (checkout / "app" / "Round.php").write_text("return 2;\n")
        edited = self.run_script("gate.py", str(checkout))
        self.git(checkout, "commit", "-qam", "more")
        moved = self.run_script("gate.py", str(checkout))

        names = "handoff checks, the change seen running, a screenshot of the change, an independent code review"
        self.assertEqual(unproven.stdout.splitlines()[-1], "proof missing for " + head[:12] + ": " + names)
        self.assertEqual(proven.stdout.splitlines()[-1], "proof complete for " + head)
        self.assertEqual(edited.stdout.splitlines()[-1], "proof missing: the checkout has uncommitted changes")
        self.assertIn(": " + names, moved.stdout.splitlines()[-1])

    def test_proof_never_lowers_a_level_and_docs_need_no_run(self) -> None:
        self.gate_rules("category invoices L1 example/billing\ntrigger migrations L3 path database/migrations/*\n")
        checkout = self.gated_change({"database/migrations/add_total.php": "up\n"})
        self.record_proof(checkout, "handoff", "runtime", "review")

        migration = self.run_script("gate.py", str(checkout))

        self.assertEqual(migration.stdout.splitlines()[0], "level L3: the user decides")
        self.assertTrue(migration.stdout.splitlines()[-1].startswith("proof complete for "))

    def test_the_gate_ignores_what_the_old_trust_ledger_left_behind(self) -> None:
        self.gate_rules("category invoices L2 example/billing\npromote-after 2\n")
        checkout = self.gated_change({"README.md": "notes\n"})
        (self.state / "agents" / "orchestrate").mkdir(parents=True, exist_ok=True)
        (self.state / "agents" / "orchestrate" / "trust.json").write_text(json.dumps({"categories": {"invoices": {"base": 2, "level": 0, "clean": 0}}, "moves": []}))

        gated = self.run_script("gate.py", str(checkout))

        self.assertEqual((gated.returncode, gated.stderr), (0, ""))
        self.assertEqual(gated.stdout.splitlines()[:2], ["level L2: the user reads the diff", "category invoices L2"])
        self.assertTrue(gated.stdout.splitlines()[-1].endswith(": handoff checks, an independent code review"))

    def test_a_mistake_stays_on_the_board_until_a_check_catches_it(self) -> None:
        wrong, fixed = self.root / "wrong", self.root / "fixed"

        for folder, rate in ((wrong, "0.1"), (fixed, "0.2")):
            folder.mkdir()
            (folder / "rate.txt").write_text(rate)

        (fixed / "rate_check.sh").write_text("grep -q 0.2 rate.txt || { echo old fee rate; exit 1; }\n")
        (wrong / "flags.sh").write_text("echo old fee rate; exit 1\n")
        (fixed / "flags.sh").write_text("echo old fee rate; exit 1\n")
        folders = ["--mistake", str(wrong), "--fix", str(fixed), "--says", "old fee rate", "--"]
        recorded = [self.run_script("mistakes.py", "record", "Billing", "FIX-7", what).stdout for what in ("assumed the old fee rate", "dropped the fee on refunds")]
        shown = self.run_script("board.py", "show").stdout
        dropped = self.run_script("board.py", "drop", "Billing", "FIX-7 check")
        refused = {
            name: self.run_script("mistakes.py", "close", "Billing", "FIX-7 check", *folders, *command)
            for name, command in {"blind": ["true"], "missing on the mistake": ["sh", "rate_check.sh"], "flags the fix too": ["sh", "flags.sh"], "no such command": ["no-such-check"]}.items()
        }
        named = self.run_script("mistakes.py", "close", "Billing", "FIX-7 check", "--mistake", str(wrong), "--fix", str(fixed), "--says", "rate_check", "--", "sh", "rate_check.sh")
        still_open = self.run_script("board.py", "show").stdout
        closed = self.run_script("mistakes.py", "close", "Billing", "FIX-7 check", *folders, "sh", str(fixed / "rate_check.sh"))
        again = self.run_script("mistakes.py", "close", "Billing", "FIX-7 check", *folders, "true")
        left = self.run_script("board.py", "show").stdout

        self.assertEqual(recorded, ["FIX-7 check\n", "FIX-7 check 2\n"])
        self.assertIn("FIX-7 check | assumed the old fee rate", shown)
        self.assertIn("FIX-7 check 2 | dropped the fee on refunds", shown)
        self.assertEqual((dropped.returncode, dropped.stderr), (1, "FIX-7 check stays on the board until mistakes.py close proves a check catches it\n"))
        self.assertEqual(
            {name: (result.returncode, result.stderr) for name, result in refused.items()},
            {
                "blind": (1, "mistakes: the check does not fail on the mistake with: old fee rate\n"),
                "missing on the mistake": (1, "mistakes: the check does not fail on the mistake with: old fee rate\n"),
                "flags the fix too": (1, "mistakes: the check fails on the fix\n"),
                "no such command": (1, "mistakes: could not run no-such-check\n"),
            },
        )
        self.assertEqual((named.returncode, named.stderr), (1, "mistakes: --says repeats the check's own command, which it prints even when it cannot run\n"))
        self.assertIn("FIX-7 check | ", still_open)
        self.assertEqual((closed.returncode, closed.stdout), (0, "FIX-7 check closed: the check catches the mistake and passes the fix\n"), closed.stderr)
        self.assertEqual((again.returncode, again.stderr), (1, "mistakes: no open mistake FIX-7 check on the Billing board\n"))
        self.assertNotIn("FIX-7 check | ", left)
        self.assertIn("FIX-7 check 2 | ", left)

    def test_cleanup_leaves_an_open_mistake_on_the_board(self) -> None:
        self.run_script("mistakes.py", "record", "Billing", "FIX-8", "assumed the old fee rate")
        self.run_script("board.py", "track", "Billing", "FIX-8 check", "--pr", "example/billing#9")
        board = self.board()
        board["tracks"][0].update(note="Next: a check that catches it", next="")
        self.board_path().write_text(json.dumps(board))
        self.write_scenario({"sessions": [], "windows": {}, "status": {}, "pull_requests": {"example/billing#9": {"state": "MERGED", "headRefOid": "1"}}})

        self.run_script("cleanup.py", "clean", "Billing")
        kept = self.run_script("board.py", "show").stdout
        closed = self.run_script("mistakes.py", "close", "Billing", "FIX-8 check", "--mistake", str(self.root), "--fix", str(self.repository), "--says", "wrong folder", "--", "sh", "-c", "test -d .git || { echo wrong ''folder; exit 1; }")
        settled = self.run_script("board.py", "show").stdout
        self.run_script("cleanup.py", "clean", "Billing")

        self.assertIn("FIX-8 check", kept)
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertIn("a check that catches it", kept)
        self.assertNotIn("a check that catches it", settled)
        self.assertNotIn("FIX-8 check", self.run_script("board.py", "show").stdout)
        self.assertEqual([item["id"] for item in json.loads((self.state / "agents" / "orchestrate" / "shipped.json").read_text())["items"]], ["FIX-8 check"])

    def test_the_gate_refuses_two_categories_with_one_name(self) -> None:
        self.gate_rules("category invoices L1 example/billing\ncategory invoices L3 example/billing-api\n")
        checkout = self.gated_change({"README.md": "notes\n"})

        gated = self.run_script("gate.py", str(checkout))

        self.assertEqual((gated.returncode, gated.stderr.splitlines()[1:]), (1, ["line 2: category invoices is already named on an earlier line"]))

    def test_the_gate_refuses_rules_it_cannot_read_and_a_folder_it_cannot_diff(self) -> None:
        self.gate_rules("category invoices L7 example/billing\ntrigger money L2 line (\ntrigger secrets L3 path .env extra\ntrgger money L3 line fee\n")
        checkout = self.gated_change({"README.md": "notes\n"})
        bad_rules = self.run_script("gate.py", str(checkout))
        self.gate_rules("")
        no_trunk = self.run_script("gate.py", str(self.repository))

        self.assertEqual(bad_rules.returncode, 1)
        self.assertEqual([line.split(":")[0] for line in bad_rules.stderr.splitlines()[1:]], ["line 1", "line 2", "line 3", "line 4"])
        self.assertEqual((no_trunk.returncode, no_trunk.stderr), (1, "gate: could not diff " + str(self.repository) + " against a trunk branch\n"))
    def pushed_checkout(self, name: str) -> pathlib.Path:
        remote = self.root / "remotes" / (name + ".git")
        checkout = self.root / "checkouts" / name
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
        subprocess.run(["git", "clone", "-q", str(remote), str(checkout)], check=True, capture_output=True)
        self.git(checkout, "commit", "-q", "--allow-empty", "-m", "start")
        self.git(checkout, "push", "-q", "origin", "main")

        return checkout.resolve()

    def idle_tabs_with_worktree(self, worktree: pathlib.Path) -> dict:
        self.open_tabs()
        self.run_script("board.py", "track", "Billing", "FIX-1", "--worktree", str(worktree), "--pr", "example/billing#4")
        windows = {
            "session:area": [
                {"window_id": "window:first", "label": "Bug fix - invoice rounding", "block_ids": ["block:first"]},
                {"window_id": "window:second", "label": "Feature - row labels", "block_ids": ["block:second"]},
            ]
        }
        scenario = {"sessions": [AREA_SESSION], "windows": windows, "status": {"block:first": ["idle"], "block:second": []}}
        self.write_scenario(scenario)
        self.calls.write_text("")

        return scenario

    def test_status_takes_in_every_tab_but_its_own(self) -> None:
        orchestrator = {"session_id": "session:orchestrator", "label": "Orchestrator"}
        self.write_scenario({
            "sessions": [AREA_SESSION, orchestrator],
            "windows": {
                "session:area": [{"window_id": "window:mine", "label": "FIX-9 - my work", "block_ids": ["block:mine"]}],
                "session:orchestrator": [{"window_id": "window:self", "label": "Orchestrator", "block_ids": ["block:self"]}],
            },
            "status": {"block:mine": ["blocked"], "block:self": ["working"]},
            "folders": {"block:mine": str(self.repository)},
            "whoami": "window:self",
        })

        status = self.run_script("sessions.py", "status")
        again = self.run_script("sessions.py", "status")

        self.assertEqual((status.stdout, again.stdout), ("Billing | FIX-9 - my work | blocked | user's tab\n", "Billing | FIX-9 - my work | blocked | user's tab\n"), status.stderr)
        self.assertEqual(
            self.board()["windows"],
            [{"session_id": "session:area", "window_id": "window:mine", "label": "FIX-9 - my work", "folder": str(self.repository), "track": "", "adopted": True}],
        )
        self.assertEqual(self.run_script("board.py", "show").stdout, "Billing\n  tab FIX-9 - my work | user's tab | -s session:area -w window:mine\n")

    def test_status_follows_a_tab_rex_moves_and_forgets_one_the_user_closed(self) -> None:
        orchestrator = {"session_id": "session:orchestrator", "label": "Orchestrator"}
        mine = {"window_id": "window:mine", "label": "Window 1", "block_ids": ["block:mine"]}
        gone = {"window_id": "window:gone", "label": "Scratch", "block_ids": ["block:gone"]}
        self.write_scenario({
            "sessions": [AREA_SESSION, orchestrator],
            "windows": {"session:area": [], "session:orchestrator": [mine, gone]},
            "status": {"block:mine": ["working"], "block:gone": ["idle"]},
        })
        self.run_script("sessions.py", "status")
        self.write_scenario({
            "sessions": [AREA_SESSION, orchestrator, {"session_id": "session:odd", "label": "🙂"}],
            "windows": {"session:area": [{**mine, "label": "FIX-9 - my work"}], "session:orchestrator": [], "session:odd": [{"window_id": "window:odd", "label": "Odd", "block_ids": ["block:odd"]}]},
            "status": {"block:mine": ["blocked"], "block:odd": ["idle"]},
        })

        status = self.run_script("sessions.py", "status")

        self.assertEqual(status.stdout, "Billing | FIX-9 - my work | blocked | user's tab\n", status.stderr)
        self.assertEqual([window["window_id"] for window in self.board()["windows"]], ["window:mine"])

    def test_retire_leaves_tabs_the_user_opened(self) -> None:
        self.write_scenario({
            "sessions": [AREA_SESSION],
            "windows": {"session:area": [{"window_id": "window:mine", "label": "FIX-9 - my work", "block_ids": ["block:mine"]}]},
            "status": {"block:mine": ["idle"]},
            "folders": {"block:mine": str(self.repository)},
        })
        self.run_script("sessions.py", "status")

        retired = self.run_script("sessions.py", "retire", "Billing")

        self.assertEqual(retired.returncode, 0, retired.stderr)
        self.assertNotIn("window close", self.calls.read_text())
        self.assertEqual([window["window_id"] for window in self.board()["windows"]], ["window:mine"])

    def arranged_scenario(self) -> dict:
        tab = lambda name: {"window_id": "window:" + name, "label": name, "block_ids": ["block:" + name]}

        return {
            "sessions": [{"session_id": "session:quiet", "label": "Quiet"}, AREA_SESSION, {"session_id": "session:orchestrator", "label": "Orchestrator"}],
            "windows": {
                "session:quiet": [tab("shell")],
                "session:area": [tab("working"), tab("blocked"), tab("idle"), tab("done"), tab("newer-error")],
                "session:orchestrator": [tab("self")],
            },
            "status": {"block:shell": [], "block:working": ["working"], "block:blocked": ["blocked"], "block:idle": ["idle"], "block:done": ["done"], "block:newer-error": ["error"], "block:self": ["working"]},
            "stamps": {"block:blocked": "2026-12-11T07:00:00+10:00", "block:newer-error": "2026-12-11T09:00:00+10:00", "block:done": "2026-12-11T08:00:00+10:00", "block:idle": "2026-12-11T08:30:00+10:00"},
            "whoami": "window:self",
        }

    def test_arrange_orders_tabs_and_sessions_by_what_they_need(self) -> None:
        self.write_scenario(self.arranged_scenario())

        arranged = self.run_script("arrange.py")
        calls_after_first = self.calls.read_text().count(" move ")
        again = self.run_script("arrange.py")

        scenario = json.loads(self.scenario.read_text())
        self.assertEqual((arranged.returncode, again.returncode), (0, 0), arranged.stderr)
        self.assertEqual([window["label"] for window in scenario["windows"]["session:area"]], ["newer-error", "blocked", "idle", "done", "working"])
        self.assertEqual([listed["label"] for listed in scenario["sessions"]], ["Orchestrator", "Billing", "Quiet"])
        self.assertEqual(self.calls.read_text().count(" move "), calls_after_first)

    def test_arrange_moves_nothing_it_could_not_read(self) -> None:
        scenario = self.arranged_scenario()
        scenario["windows"].pop("session:quiet")
        self.write_scenario(scenario)

        arranged = self.run_script("arrange.py")

        self.assertEqual(arranged.returncode, 0, arranged.stderr)
        self.assertNotIn("session move", self.calls.read_text())
        self.assertIn("window move -s session:area", self.calls.read_text())

    def test_retire_closes_idle_tabs_and_keeps_their_tracks(self) -> None:
        self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))

        retired = self.run_script("sessions.py", "retire", "billing")
        status = self.run_script("sessions.py", "status", "Billing")

        self.assertEqual((retired.returncode, retired.stdout), (0, "retired Billing: closed 2 tabs\nwatch example/billing#4\n"), retired.stderr)
        self.assertIn("window close -s session:area window:first\n", self.calls.read_text())
        self.assertIn("window close -s session:area window:second\n", self.calls.read_text())
        self.assertIn("kill session:area\n", self.calls.read_text())
        self.assertEqual(status.stdout, "Billing | Bug fix - invoice rounding | retired | FIX-1\nBilling | Feature - row labels | retired\n")
        self.assertEqual([track["id"] for track in self.board()["tracks"]], ["FIX-1"])

    def test_retire_keeps_a_session_that_still_has_other_tabs(self) -> None:
        scenario = self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))
        scenario["windows"]["session:area"].append({"window_id": "window:own", "label": "Notes", "block_ids": ["block:own"]})
        self.write_scenario(scenario)

        retired = self.run_script("sessions.py", "retire", "Billing")

        self.assertEqual(retired.returncode, 0, retired.stderr)
        self.assertNotIn("kill", self.calls.read_text())
        self.assertEqual([window["window_id"] for window in json.loads(self.scenario.read_text())["windows"]["session:area"]], ["window:own"])

    def test_retire_refuses_while_an_agent_is_busy_or_unreadable(self) -> None:
        scenario = self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))

        split = {"session:area": [{**scenario["windows"]["session:area"][0], "block_ids": ["block:first", "block:split"]}, scenario["windows"]["session:area"][1]]}
        cases = (
            ({"block:first": ["working"]}, {}, scenario["windows"], "working"),
            ({"block:first": ["idle", "blocked"]}, {}, scenario["windows"], "blocked"),
            ({"block:first": ["error"]}, {}, scenario["windows"], "error"),
            ({"block:first": ["idle"], "block:split": ["working"]}, {}, split, "working"),
            ({"block:first": ["idle"], "block:split": []}, {"block:split": "npm"}, split, "running"),
        )

        for states, foreground, windows, shown in cases:
            self.write_scenario({**scenario, "windows": windows, "status": {**states, "block:second": []}, "foreground": foreground})

            refused = self.run_script("sessions.py", "retire", "Billing")

            self.assertEqual((refused.returncode, refused.stdout), (1, "Billing stays open:\n  Bug fix - invoice rounding: " + shown + "\n"), shown)

        self.write_scenario({**scenario, "fail": True})
        unreadable = self.run_script("sessions.py", "retire", "Billing")

        self.assertEqual(unreadable.stdout, "Billing stays open:\n  Bug fix - invoice rounding: unknown\n  Feature - row labels: unknown\n")
        self.assertNotIn("window close", self.calls.read_text())
        self.assertEqual(len(self.board()["windows"]), 2)

    def test_retire_refuses_work_that_exists_only_here(self) -> None:
        dirty = self.pushed_checkout("billing-dirty")
        (dirty / "notes.txt").write_text("draft")
        (dirty / "plan.txt").write_text("draft")
        unpushed = self.pushed_checkout("billing-unpushed")
        self.git(unpushed, "commit", "-q", "--allow-empty", "-m", "local only")
        no_remote = self.root / "checkouts" / "billing-local"
        subprocess.run(["git", "init", "-q", "-b", "main", str(no_remote)], check=True)
        self.git(no_remote, "commit", "-q", "--allow-empty", "-m", "local only")
        scratch = self.pushed_checkout("billing-scratch")
        (scratch / "draft" / "deep").mkdir(parents=True)
        (scratch / "draft" / "deep" / "notes.txt").write_text("draft")
        tab_worktree = self.root / "checkouts" / "billing-tab"
        self.git(self.pushed_checkout("billing-main"), "worktree", "add", "-q", "-b", "tab-work", str(tab_worktree))
        self.git(tab_worktree, "commit", "-q", "--allow-empty", "-m", "local only")
        self.idle_tabs_with_worktree(dirty)
        self.run_script(
            "board.py",
            "track",
            "Billing",
            "FIX-2",
            "--worktree",
            str(unpushed),
            "--worktree",
            str(no_remote.resolve()),
            "--worktree",
            str(self.root / "gone"),
            "--scratch",
            str(scratch),
        )
        board = self.board()
        board["windows"][1]["folder"] = str(tab_worktree.resolve())
        self.board_path().write_text(json.dumps(board))

        refused = self.run_script("sessions.py", "retire", "Billing")

        self.assertEqual(
            (refused.returncode, refused.stdout),
            (
                1,
                "Billing stays open:\n"
                + "  " + str(dirty) + ": 2 uncommitted files\n"
                + "  " + str(unpushed) + ": commits on no remote\n"
                + "  " + str(no_remote.resolve()) + ": commits on no remote\n"
                + "  " + str(scratch) + ": 1 uncommitted file\n"
                + "  " + str(tab_worktree.resolve()) + ": commits on no remote\n",
            ),
        )
        self.assertNotIn("window close", self.calls.read_text())

    def test_retire_keeps_a_tab_rex_could_not_close_and_retires_the_rest(self) -> None:
        scenario = self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))
        self.write_scenario({**scenario, "refuse_close": ["window:first"]})

        retired = self.run_script("sessions.py", "retire", "Billing")
        status = self.run_script("sessions.py", "status", "Billing")

        self.assertEqual(
            (retired.returncode, retired.stdout),
            (1, "retired Billing: closed 1 tab\nwatch example/billing#4\nBilling kept open:\n  Bug fix - invoice rounding: rex could not close it\n"),
        )
        self.assertNotIn("kill", self.calls.read_text())
        self.assertEqual(status.stdout, "Billing | Bug fix - invoice rounding | idle | FIX-1\nBilling | Feature - row labels | retired\n")

    def test_close_shuts_one_finished_tab_and_forgets_it(self) -> None:
        scenario = self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))
        scenario["windows"]["session:area"] = scenario["windows"]["session:area"][1:]
        self.write_scenario(scenario)

        closed = self.run_script("sessions.py", "close", "Billing", "Feature - row labels")

        self.assertEqual((closed.returncode, closed.stdout), (0, "closed Billing | Feature - row labels\n"), closed.stderr)
        self.assertEqual(self.calls.read_text().count("window close"), 1)
        self.assertIn("kill session:area\n", self.calls.read_text())
        self.assertEqual([window["label"] for window in self.board()["windows"]], ["Bug fix - invoice rounding"])
        self.assertEqual(self.board().get("retired", []), [])

    def test_close_refuses_a_busy_tracked_or_users_tab_and_local_only_work(self) -> None:
        scenario = self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))
        scenario["status"]["block:second"] = ["working"]
        self.write_scenario(scenario)
        busy = self.run_script("sessions.py", "close", "Billing", "Feature - row labels")
        tracked = self.run_script("sessions.py", "close", "Billing", "Bug fix - invoice rounding")
        tab_worktree = self.root / "checkouts" / "billing-review"
        self.git(self.pushed_checkout("billing-main"), "worktree", "add", "-q", "-b", "review", str(tab_worktree))
        self.git(tab_worktree, "commit", "-q", "--allow-empty", "-m", "local only")
        scenario["status"]["block:second"] = ["idle"]
        self.write_scenario(scenario)
        board = self.board()
        board["windows"][1]["folder"] = str(tab_worktree.resolve())
        self.board_path().write_text(json.dumps(board))
        local = self.run_script("sessions.py", "close", "Billing", "Feature - row labels")
        board["windows"][1]["adopted"] = True
        self.board_path().write_text(json.dumps(board))
        users = self.run_script("sessions.py", "close", "Billing", "Feature - row labels")

        self.assertEqual((busy.returncode, busy.stdout), (1, "Feature - row labels: working\n"))
        self.assertEqual((tracked.returncode, tracked.stdout), (1, "Bug fix - invoice rounding is on track FIX-1, so retire the area instead\n"))
        self.assertEqual((local.returncode, local.stdout), (1, str(tab_worktree.resolve()) + ": commits on no remote\n"))
        self.assertEqual((users.returncode, users.stderr), (1, "no tab Feature - row labels opened from here in Billing\n"))
        self.assertNotIn("window close", self.calls.read_text())

    def test_retire_and_reopen_need_a_known_area(self) -> None:
        self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))

        empty = self.run_script("sessions.py", "retire", "")
        dashes = self.run_script("sessions.py", "reopen", " - ", "Bug fix - invoice rounding", "--", "claude")
        unknown = self.run_script("sessions.py", "retire", "Reports")

        self.assertEqual((empty.returncode, dashes.returncode), (2, 2))
        self.assertEqual((unknown.returncode, unknown.stderr), (1, "no board for Reports\n"))
        self.assertEqual(self.calls.read_text(), "")
        self.assertEqual(len(self.board()["windows"]), 2)

    def test_a_failed_reopen_keeps_the_tab_retired(self) -> None:
        self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))
        self.run_script("sessions.py", "retire", "Billing")
        board = self.board()
        board["retired"][0]["folder"] = str(self.root / "moved")
        self.board_path().write_text(json.dumps(board))

        reopened = self.run_script("sessions.py", "reopen", "Billing", "Bug fix - invoice rounding", "--", "claude")

        self.assertEqual(reopened.returncode, 2)
        self.assertEqual(sorted(window["label"] for window in self.board()["retired"]), ["Bug fix - invoice rounding", "Feature - row labels"])

    def test_reopen_starts_a_retired_tab_again_with_a_new_command(self) -> None:
        self.idle_tabs_with_worktree(self.pushed_checkout("billing-fix"))
        self.run_script("sessions.py", "retire", "Billing")

        reopened = self.run_script("sessions.py", "reopen", "Billing", "Bug fix - invoice rounding", "--", "claude", "resume FIX-1")
        unknown = self.run_script("sessions.py", "reopen", "Billing", "Bug fix - invoice rounding", "--", "claude")
        status = self.status_with({**json.loads(self.scenario.read_text()), "status": {"block:first-new": []}})

        self.assertEqual((reopened.returncode, reopened.stdout), (0, "Billing session:created window:first\n"), reopened.stderr)
        self.assertIn("new Billing --window Bug fix - invoice rounding --cwd " + str(self.repository) + " --json -- claude resume FIX-1", self.calls.read_text())
        self.assertEqual((unknown.returncode, unknown.stderr), (1, "no retired tab Bug fix - invoice rounding on the Billing board\n"))
        self.assertEqual(status, "Billing | Bug fix - invoice rounding | no agent | FIX-1\nBilling | Feature - row labels | retired\n")

    def trust_screen(self, folder: str, chosen: int, repository: str) -> str:
        pane_width = 78
        wrapped_path = [" " + folder[start : start + pane_width] for start in range(0, len(folder), pane_width)]
        yes = "Yes, I trust this folder and its repository" if repository else "Yes, I trust this folder"
        choices = [" " + ("❯ " if index == chosen else "  ") + choice for index, choice in enumerate(("No, exit", yes))]
        question = " Quick safety check: Is this a project you created or one you trust?"
        repository_note = [" This folder is part of the repository at:", " " + repository, " Saying yes trusts that whole repository.", ""] if repository else []

        return "\n".join(["─" * 80, " Accessing workspace:", "", *wrapped_path, "", question, "", " Security guide", "", *repository_note, *choices, "", " enter to confirm · esc to cancel", ""])

    def open_with_trust_prompt(self, shown_folder: str, *options: str, repository: str = "") -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        folder = self.repository / "worktrees" / "a-worktree-whose-name-is-long-enough-to-wrap-in-the-prompt"
        folder.mkdir(parents=True)
        shown = shown_folder.replace("{folder}", str(folder))
        self.write_scenario({
            "sessions": [AREA_SESSION],
            "windows": {"session:area": []},
            "status": {"block:added": ["blocked"]} if shown else {"block:added": []},
            "screens": {"block:added": self.trust_screen(shown, 0, repository)} if shown else {},
            "screens_after_key": {"down": self.trust_screen(shown, 1, repository)},
        })
        opened = subprocess.run(
            [sys.executable, str(self.scripts / "sessions.py"), "open", str(folder), "Feature - row labels", *options, "--", "claude"],
            env=self.environment,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=30,
        )

        return opened, folder

    def keys_sent(self) -> list[str]:
        return [line for line in self.calls.read_text().splitlines() if line.startswith("send")]

    def test_open_accepts_the_trust_prompt_that_names_the_folder_it_opened(self) -> None:
        opened, folder = self.open_with_trust_prompt("{folder}")

        self.assertGreater(len(str(folder)), 78)
        self.assertEqual((opened.returncode, opened.stdout), (0, "Billing session:area window:added\n"), opened.stderr)
        self.assertIn("capture -s session:area -b block:added", self.calls.read_text())
        self.assertEqual(self.keys_sent(), ["send-key -s session:area -b block:added down", "send-key -s session:area -b block:added enter"])

    def test_open_accepts_the_trust_prompt_for_a_worktree_it_opened_and_its_repository(self) -> None:
        opened, _ = self.open_with_trust_prompt("{folder}", repository=str(self.repository))

        self.assertEqual(opened.returncode, 0, opened.stderr)
        self.assertEqual(self.keys_sent(), ["send-key -s session:area -b block:added down", "send-key -s session:area -b block:added enter"])

    def test_open_leaves_a_trust_prompt_for_another_folder_alone(self) -> None:
        opened, _ = self.open_with_trust_prompt("{folder}-elsewhere")

        self.assertEqual(opened.returncode, 0, opened.stderr)
        self.assertIn("capture -s session:area -b block:added", self.calls.read_text())
        self.assertEqual(self.keys_sent(), [])

    def test_open_stops_watching_after_a_bounded_wait_when_no_trust_prompt_appears(self) -> None:
        started = time.monotonic()
        opened, _ = self.open_with_trust_prompt("", "--trust-wait-seconds", "1")
        elapsed = time.monotonic() - started

        self.assertEqual((opened.returncode, opened.stdout), (0, "Billing session:area window:added\n"), opened.stderr)
        self.assertGreaterEqual(elapsed, 1)
        self.assertIn("capture -s session:area -b block:added", self.calls.read_text())
        self.assertEqual(self.keys_sent(), [])

    def merged_worktree(self, branch: str) -> tuple[pathlib.Path, pathlib.Path, str]:
        main_checkout = self.pushed_checkout("billing-" + branch + "-main")
        worktree = self.root / "checkouts" / branch
        self.git(main_checkout, "worktree", "add", "-q", "-b", branch, str(worktree))
        self.git(worktree, "commit", "-q", "--allow-empty", "-m", "fix")
        self.git(worktree, "push", "-q", "origin", branch)
        self.git(worktree, "push", "-q", "origin", "--delete", branch)
        self.git(main_checkout, "fetch", "-q", "--prune")
        head = subprocess.run(["git", "-C", str(worktree), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

        return main_checkout, worktree.resolve(), head

    def finished_track(self, track_id: str, worktree: pathlib.Path, head: str, state: str = "MERGED") -> None:
        reference = "example/billing#" + track_id.split("-")[-1]
        self.run_script("board.py", "track", "Billing", track_id, "--worktree", str(worktree), "--pr", reference)
        scenario = json.loads(self.scenario.read_text())
        scenario.setdefault("pull_requests", {})[reference] = {"state": state, "headRefOid": head}
        self.write_scenario(scenario)

    def branches(self, checkout: pathlib.Path) -> list[str]:
        return subprocess.run(["git", "-C", str(checkout), "branch", "--format=%(refname:short)"], capture_output=True, text=True, check=True).stdout.split()

    def test_clean_removes_a_finished_tracks_worktree_and_branch(self) -> None:
        main_checkout, worktree, head = self.merged_worktree("fix-1")
        self.finished_track("FIX-1", worktree, head)
        self.run_script("board.py", "report", "Billing", "FIX-1", "done", "Refunds send one email")
        board = self.board()
        board["retired"] = [{"label": "Bug fix - invoice rounding", "folder": str(worktree), "track": "FIX-1"}]
        self.board_path().write_text(json.dumps(board))

        cleaned = self.run_script("cleanup.py", "clean")

        self.assertEqual((cleaned.returncode, cleaned.stdout), (0, "Billing | FIX-1 | cleaned, removed 1 checkout(s)\n"), cleaned.stderr)
        shipped = json.loads((self.state / "agents" / "orchestrate" / "shipped.json").read_text())["items"]
        self.assertEqual([(item["area"], item["id"], item["done"], item["pull_requests"]) for item in shipped], [("Billing", "FIX-1", "Refunds send one email", ["example/billing#1 merged"])])
        self.assertFalse(worktree.exists())
        self.assertEqual(self.branches(main_checkout), ["main"])
        self.assertEqual((self.board()["tracks"], self.board()["retired"]), ([], []))

    def test_clean_leaves_tracks_still_in_progress(self) -> None:
        _, worktree, head = self.merged_worktree("fix-1")
        self.finished_track("FIX-1", worktree, head, state="OPEN")
        self.run_script("board.py", "track", "Billing", "FIX-2", "--worktree", str(worktree))

        cleaned = self.run_script("cleanup.py", "clean", "Billing")

        self.assertEqual((cleaned.returncode, cleaned.stdout), (0, ""))
        self.assertTrue(worktree.exists())
        self.assertEqual([track["id"] for track in self.board()["tracks"]], ["FIX-1", "FIX-2"])

    def test_clean_asks_instead_of_removing_work_it_cannot_prove_safe(self) -> None:
        _, dirty, dirty_head = self.merged_worktree("fix-1")
        (dirty / "notes.txt").write_text("draft")
        _, ahead, ahead_head = self.merged_worktree("fix-2")
        self.git(ahead, "commit", "-q", "--allow-empty", "-m", "after review")
        main_checkout, locked, locked_head = self.merged_worktree("fix-3")
        self.git(main_checkout, "worktree", "lock", "--reason", "agent session", str(locked))
        _, in_use, in_use_head = self.merged_worktree("fix-4")
        (in_use / "packages").mkdir()
        plain = self.pushed_checkout("billing-plain")
        _, shared, shared_head = self.merged_worktree("fix-7")
        self.finished_track("FIX-1", dirty, dirty_head)
        self.finished_track("FIX-2", ahead, ahead_head)
        self.finished_track("FIX-3", locked, locked_head)
        self.finished_track("FIX-4", in_use, in_use_head)
        self.finished_track("FIX-5", plain, "0" * 40)
        self.run_script("sessions.py", "open", str(in_use / "packages"), "Bug fix - export", "--track", "FIX-4", "--", "claude")
        scenario = json.loads(self.scenario.read_text())
        scenario["folders"] = {"block:first-new": str(in_use / "packages")}
        self.write_scenario(scenario)
        self.run_script("board.py", "track", "Billing", "FIX-6", "--pr", "example/billing#99")
        self.finished_track("FIX-7", shared, shared_head)
        self.run_script("board.py", "track", "Reports", "FIX-8", "--scratch", str(shared))

        cleaned = self.run_script("cleanup.py", "clean")

        self.assertEqual(
            (cleaned.returncode, cleaned.stdout),
            (
                1,
                "Billing | FIX-1 needs you:\n  " + str(dirty) + ": 1 uncommitted file\n"
                + "Billing | FIX-2 needs you:\n  " + str(ahead) + ": commits on no remote\n"
                + "Billing | FIX-3 needs you:\n  " + str(locked) + ": locked (agent session)\n"
                + "Billing | FIX-4 needs you:\n  " + str(in_use) + ": tab Bug fix - export is still open there\n"
                + "Billing | FIX-5 needs you:\n  " + str(plain) + ": not the root of a linked worktree, so it is left for you\n"
                + "Billing | FIX-6 | could not read example/billing#99\n"
                + "Billing | FIX-7 needs you:\n  " + str(shared) + ": Reports | FIX-8 also records it\n",
            ),
        )
        self.assertTrue(all(path.exists() for path in (dirty, ahead, locked, in_use, plain, shared)))
        self.assertEqual(len(self.board()["tracks"]), 7)

    def test_clean_runs_the_configured_teardown_and_reports_one_that_fails(self) -> None:
        _, worktree, head = self.merged_worktree("fix-1")
        _, stuck, stuck_head = self.merged_worktree("fix-2")
        deleted_main, deleted, deleted_head = self.merged_worktree("fix-3")
        log = self.root / "teardown.log"
        (self.config / "agents" / "orchestrate").write_text(
            "teardown " + str(self.root) + "/checkouts/fix-1 test -n \"${HOME}\" && echo {name} {branch} > " + str(log) + " && git worktree remove {path}\n"
            + "teardown " + str(self.root) + "/checkouts/fix-2 echo refused >&2; exit 1\n"
            + "teardown " + str(self.root) + "/checkouts/fix-3 rm -rf {path}\n"
        )
        self.finished_track("FIX-1", worktree, head)
        self.finished_track("FIX-2", stuck, stuck_head, state="CLOSED")
        self.finished_track("FIX-3", deleted, deleted_head)

        cleaned = self.run_script("cleanup.py", "clean")

        self.assertEqual(
            (cleaned.returncode, cleaned.stdout),
            (
                1,
                "Billing | FIX-1 | cleaned, removed 1 checkout(s)\nBilling | FIX-2 needs you:\n  " + str(stuck) + ": teardown left it in place (refused)\n"
                + "Billing | FIX-3 | cleaned, removed 1 checkout(s)\n",
            ),
        )
        self.assertEqual(log.read_text(), "fix-1 fix-1\n")
        self.assertTrue(stuck.exists())
        self.assertEqual(self.branches(deleted_main), ["main"])

    def test_clean_removes_nothing_on_a_track_while_one_of_its_checkouts_needs_the_user(self) -> None:
        _, worktree, head = self.merged_worktree("fix-1")
        _, scratch, _ = self.merged_worktree("fix-1-scratch")
        self.git(scratch, "push", "-q", "origin", "HEAD:refs/heads/kept")
        self.git(scratch, "fetch", "-q")
        (scratch / "notes.txt").write_text("draft")
        self.finished_track("FIX-1", worktree, head)
        self.run_script("board.py", "track", "Billing", "FIX-1", "--scratch", str(scratch))

        cleaned = self.run_script("cleanup.py", "clean")

        track = self.board()["tracks"][0]
        self.assertEqual((cleaned.returncode, cleaned.stdout), (1, "Billing | FIX-1 needs you:\n  " + str(scratch) + ": 1 uncommitted file\n"))
        self.assertTrue(worktree.exists())
        self.assertEqual((track["worktrees"], track["scratch"]), ([str(worktree)], [str(scratch)]))

    def test_clean_handles_a_teardown_that_also_removes_a_paired_checkout(self) -> None:
        main_checkout, worktree, head = self.merged_worktree("fix-1")
        paired = self.root / "checkouts" / "fix-1-pair"
        self.git(main_checkout, "worktree", "add", "-q", "-b", "fix-1-pair", str(paired))
        (self.config / "agents" / "orchestrate").write_text("teardown " + str(worktree) + " git worktree remove {path} && git worktree remove " + str(paired.resolve()) + "\n")
        self.finished_track("FIX-1", worktree, head)
        self.run_script("board.py", "track", "Billing", "FIX-1", "--worktree", str(paired), "--scratch", str(worktree))

        cleaned = self.run_script("cleanup.py", "clean")

        self.assertEqual((cleaned.returncode, cleaned.stdout), (0, "Billing | FIX-1 | cleaned, removed 2 checkout(s)\n"), cleaned.stderr)
        self.assertEqual(self.branches(main_checkout), ["main"])

    def test_clean_checks_the_siblings_a_teardown_removes_before_running_it(self) -> None:
        _, worktree, head = self.merged_worktree("fix-1")
        parser_checkout = self.pushed_checkout("parser-main")
        sibling = self.root / "paired" / "fix-1"
        self.git(parser_checkout, "worktree", "add", "-q", "-b", "fix-1", str(sibling))
        (sibling / "notes.txt").write_text("draft")
        (self.config / "agents" / "orchestrate").write_text(
            "siblings " + str(self.root) + "/checkouts/* " + str(self.root) + "/paired/{name}\n"
            "teardown " + str(self.root) + "/checkouts/* git worktree remove {path} && git -C " + str(parser_checkout) + " worktree remove --force " + str(sibling) + "\n"
        )
        self.finished_track("FIX-1", worktree, head)

        cleaned = self.run_script("cleanup.py", "clean")

        (sibling / "notes.txt").unlink()
        cleaned_after = self.run_script("cleanup.py", "clean")

        self.assertEqual((cleaned.returncode, cleaned.stdout), (1, "Billing | FIX-1 needs you:\n  " + str(sibling) + ": 1 uncommitted file\n"), cleaned.stderr)
        self.assertEqual((cleaned_after.returncode, worktree.exists(), sibling.exists()), (0, False, False), cleaned_after.stderr)

    def test_strays_lists_worktrees_no_track_or_tab_owns(self) -> None:
        main_checkout, owned, _ = self.merged_worktree("fix-1")
        stray = self.root / "checkouts" / "forgotten"
        self.git(main_checkout, "worktree", "add", "-q", "-b", "forgotten", str(stray))
        self.git(main_checkout, "worktree", "lock", str(stray))
        (owned / "packages").mkdir()
        self.run_script("board.py", "track", "Billing", "FIX-1", "--worktree", str(owned / "packages"))

        listed = self.run_script("cleanup.py", "strays")

        self.assertEqual((listed.returncode, listed.stdout), (0, "stray " + str(stray.resolve()) + " | forgotten | locked\n"))
        self.assertTrue(stray.exists())

    def user_tab(self, label: str, block: str, folder: pathlib.Path, transcript_folders: list[pathlib.Path] | None = None) -> None:
        scenario = json.loads(self.scenario.read_text())
        scenario["sessions"] = [*scenario["sessions"], *([] if any(listed["session_id"] == "session:website" for listed in scenario["sessions"]) else [{"session_id": "session:website", "label": "Website"}])]
        scenario["windows"].setdefault("session:website", []).append({"window_id": "window:" + block, "label": label, "block_ids": ["block:" + block]})
        scenario.setdefault("folders", {})["block:" + block] = str(folder)

        if transcript_folders is not None:
            claude_home = self.home / ".claude"
            transcript = claude_home / "projects" / str(folder).replace(os.sep, "-") / (block + "-session.jsonl")
            transcript.parent.mkdir(parents=True, exist_ok=True)
            transcript.write_text("".join(json.dumps({"type": "user", "cwd": str(path)}) + "\n" + json.dumps({"type": "summary"}) + "\n" for path in transcript_folders))
            self.environment["CLAUDE_CONFIG_DIR"] = str(claude_home)
            command = ["claude", "--resume", block + "-session", "-n", label]
            scenario.setdefault("resume_records", {})["block:" + block] = [{"program": "claude", "cwd": str(folder), "chosen": True, "command": command}]

        self.write_scenario(scenario)

    def test_clean_refuses_a_worktree_an_open_tab_works_in_whatever_folder_it_was_opened_from(self) -> None:
        _, in_pane, in_pane_head = self.merged_worktree("fix-1")
        _, moved_into, moved_into_head = self.merged_worktree("fix-2")
        _, left, left_head = self.merged_worktree("fix-3")
        (in_pane / "packages").mkdir()
        self.finished_track("FIX-1", in_pane, in_pane_head)
        self.finished_track("FIX-2", moved_into, moved_into_head)
        self.finished_track("FIX-3", left, left_head)
        board = self.board()
        board["windows"] = [{"session_id": "session:website", "window_id": "window:spike", "label": "Spike - LLM decider", "folder": str(self.root), "track": "", "adopted": True}]
        self.board_path().write_text(json.dumps(board))
        self.user_tab("Spike - LLM decider", "spike", in_pane / "packages")
        self.user_tab("Docs - notes", "notes", self.root, [left, moved_into / "src"])

        cleaned = self.run_script("cleanup.py", "clean")

        self.assertEqual(
            (cleaned.returncode, cleaned.stdout),
            (
                1,
                "Billing | FIX-1 needs you:\n  " + str(in_pane) + ": tab Spike - LLM decider is still open there\n"
                + "Billing | FIX-2 needs you:\n  " + str(moved_into) + ": tab Docs - notes is still open there\n"
                + "Billing | FIX-3 | cleaned, removed 1 checkout(s)\n",
            ),
            cleaned.stderr,
        )
        self.assertEqual((in_pane.exists(), moved_into.exists(), left.exists()), (True, True, False))

    def test_clean_asks_rex_again_for_each_track_after_earlier_teardowns(self) -> None:
        _, first, first_head = self.merged_worktree("fix-1")
        _, second, second_head = self.merged_worktree("fix-2")
        self.finished_track("FIX-1", first, first_head)
        self.finished_track("FIX-2", second, second_head)
        before = self.scenario.read_text()
        self.user_tab("Spike - LLM decider", "spike", second)
        after = self.root / "scenario-after-teardown.json"
        after.write_text(self.scenario.read_text())
        self.scenario.write_text(before)
        (self.config / "agents" / "orchestrate").write_text("teardown " + str(first) + " git worktree remove {path} && cp " + shlex.quote(str(after)) + " " + shlex.quote(str(self.scenario)) + "\n")

        cleaned = self.run_script("cleanup.py", "clean")

        self.assertEqual(
            (cleaned.returncode, cleaned.stdout),
            (1, "Billing | FIX-1 | cleaned, removed 1 checkout(s)\nBilling | FIX-2 needs you:\n  " + str(second) + ": tab Spike - LLM decider is still open there\n"),
            cleaned.stderr,
        )
        self.assertEqual((first.exists(), second.exists()), (False, True))

    def test_clean_removes_nothing_while_rex_cannot_say_where_a_tab_works(self) -> None:
        _, worktree, head = self.merged_worktree("fix-1")
        self.finished_track("FIX-1", worktree, head)
        self.user_tab("Spike - LLM decider", "spike", self.root)
        scenario = json.loads(self.scenario.read_text())
        self.write_scenario({**scenario, "unanswered": ["block:spike"]})

        unanswered = self.run_script("cleanup.py", "clean")

        self.environment["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude")
        self.write_scenario({**scenario, "resume_records": {"block:spike": [{"program": "claude", "chosen": True, "command": ["claude", "--resume", "lost-session"]}]}})
        no_transcript = self.run_script("cleanup.py", "clean")

        self.write_scenario({**scenario, "fail": True})
        unlisted = self.run_script("cleanup.py", "clean")

        refused = "Billing | FIX-1 needs you:\n  " + str(worktree) + ": rex could not tell where tab Spike - LLM decider works\n"
        self.assertEqual((unanswered.returncode, unanswered.stdout), (1, refused), unanswered.stderr)
        self.assertEqual((no_transcript.returncode, no_transcript.stdout), (1, refused), no_transcript.stderr)
        self.assertEqual((unlisted.returncode, unlisted.stdout), (1, "Billing | FIX-1 needs you:\n  " + str(worktree) + ": rex could not list the open tabs\n"), unlisted.stderr)
        self.assertTrue(worktree.exists())

    def finished_track_tab(self) -> tuple[dict, pathlib.Path]:
        _, worktree, head = self.merged_worktree("fix-1")
        scenario = self.idle_tabs_with_worktree(worktree)
        board = self.board()
        board["windows"][0]["folder"] = str(worktree)
        self.board_path().write_text(json.dumps(board))
        scenario["status"]["block:second"] = ["working"]
        scenario["folders"] = {"block:first": str(worktree), "block:second": str(self.repository)}
        scenario["pull_requests"] = {"example/billing#4": {"state": "MERGED", "headRefOid": head}}
        self.write_scenario(scenario)

        return scenario, worktree

    def test_clean_closes_a_finished_tracks_idle_tab_while_another_tab_works(self) -> None:
        _, worktree = self.finished_track_tab()

        cleaned = self.run_script("cleanup.py", "clean")

        self.assertEqual((cleaned.returncode, cleaned.stdout), (0, "Billing | FIX-1 | cleaned, closed 1 tab, removed 1 checkout(s)\n"), cleaned.stderr)
        self.assertEqual(re.findall(r"window close .*", self.calls.read_text()), ["window close -s session:area window:first"])
        self.assertEqual([window["label"] for window in self.board()["windows"]], ["Feature - row labels"])
        self.assertEqual((self.board()["tracks"], worktree.exists()), ([], False))

    def test_clean_keeps_a_finished_tracks_tab_it_cannot_prove_idle_or_safe(self) -> None:
        tab_worktree = self.root / "checkouts" / "billing-tab"
        self.git(self.pushed_checkout("billing-main"), "worktree", "add", "-q", "-b", "tab-work", str(tab_worktree))
        self.git(tab_worktree, "commit", "-q", "--allow-empty", "-m", "local only")
        scenario, worktree = self.finished_track_tab()
        in_checkout = "  " + str(worktree) + ": tab Bug fix - invoice rounding is still open there\n"
        cases = (
            ("busy in its worktree", worktree, ["working"], False, "  Bug fix - invoice rounding: working\n" + in_checkout),
            ("busy elsewhere", self.repository, ["working"], False, "  Bug fix - invoice rounding: working\n"),
            ("unreadable", worktree, None, False, "  Bug fix - invoice rounding: unknown\n" + in_checkout),
            ("local-only work", tab_worktree.resolve(), ["idle"], False, "  " + str(tab_worktree.resolve()) + ": commits on no remote\n"),
            ("the user's", worktree, ["idle"], True, in_checkout),
        )

        for name, folder, states, adopted, reasons in cases:
            board = self.board()
            board["windows"][0].update(folder=str(folder), adopted=adopted)
            self.board_path().write_text(json.dumps(board))
            status = {"block:second": ["working"], **({"block:first": states} if states else {})}
            self.write_scenario({**scenario, "status": status, "folders": {**scenario["folders"], "block:first": str(folder)}})

            kept = self.run_script("cleanup.py", "clean")

            self.assertEqual((kept.returncode, kept.stdout), (1, "Billing | FIX-1 needs you:\n" + reasons), name + ": " + kept.stderr)

        self.assertNotIn("window close", self.calls.read_text())
        self.assertEqual([window["label"] for window in self.board()["windows"]], ["Bug fix - invoice rounding", "Feature - row labels"])
        self.assertEqual(([track["id"] for track in self.board()["tracks"]], worktree.exists()), (["FIX-1"], True))

    def test_clean_keeps_a_finished_tracks_tab_while_its_worktree_holds_local_work(self) -> None:
        _, worktree = self.finished_track_tab()
        board = self.board()
        board["windows"][0]["folder"] = str(self.repository)
        self.board_path().write_text(json.dumps(board))
        (worktree / "notes.txt").write_text("draft")

        kept = self.run_script("cleanup.py", "clean")

        reasons = "  " + str(worktree) + ": tab Bug fix - invoice rounding is still open there\n  " + str(worktree) + ": 1 uncommitted file\n"
        self.assertEqual((kept.returncode, kept.stdout), (1, "Billing | FIX-1 needs you:\n" + reasons), kept.stderr)
        self.assertNotIn("window close", self.calls.read_text())
        self.assertEqual(len(self.board()["windows"]), 2)

    def test_clean_follows_a_finished_tracks_tab_rex_moved_and_counts_only_tabs_it_closed(self) -> None:
        scenario, worktree = self.finished_track_tab()
        moved = {"session:area": scenario["windows"]["session:area"][1:], "session:other": scenario["windows"]["session:area"][:1]}
        self.write_scenario({**scenario, "sessions": [AREA_SESSION, {"session_id": "session:other", "label": "Billing"}], "windows": moved, "status": {**scenario["status"], "block:first": ["working"]}})

        busy = self.run_script("cleanup.py", "clean")

        self.write_scenario({**scenario, "windows": {"session:area": scenario["windows"]["session:area"][1:]}})
        gone = self.run_script("cleanup.py", "clean")

        self.assertEqual((busy.returncode, busy.stdout), (1, "Billing | FIX-1 needs you:\n  Bug fix - invoice rounding: working\n  " + str(worktree) + ": tab Bug fix - invoice rounding is still open there\n"), busy.stderr)
        self.assertEqual((gone.returncode, gone.stdout), (0, "Billing | FIX-1 | cleaned, removed 1 checkout(s)\n"), gone.stderr)
        self.assertNotIn("window close", self.calls.read_text())
        self.assertEqual([window["label"] for window in self.board()["windows"]], ["Feature - row labels"])

    def test_strays_leaves_out_worktrees_an_open_tab_works_in(self) -> None:
        main_checkout, owned, _ = self.merged_worktree("fix-1")
        in_use = self.root / "checkouts" / "spike"
        stray = self.root / "checkouts" / "forgotten"
        self.git(main_checkout, "worktree", "add", "-q", "-b", "spike", str(in_use))
        self.git(main_checkout, "worktree", "add", "-q", "-b", "forgotten", str(stray))
        self.run_script("board.py", "track", "Billing", "FIX-1", "--worktree", str(owned))
        self.user_tab("Spike - LLM decider", "spike", self.root, [in_use.resolve()])

        listed = self.run_script("cleanup.py", "strays")

        self.write_scenario({**json.loads(self.scenario.read_text()), "fail": True})
        unlisted = self.run_script("cleanup.py", "strays")

        self.assertEqual((listed.returncode, listed.stdout), (0, "stray " + str(stray.resolve()) + " | forgotten\n"), listed.stderr)
        self.assertEqual((unlisted.returncode, unlisted.stdout), (1, "strays not listed: rex could not list the open tabs\n"), unlisted.stderr)
    def panel_scenario(self) -> None:
        self.open_tabs()
        scenario = self.tabs_scenario(["blocked"], ["working"])
        scenario["windows"]["session:area"][0]["label"] = "Bug fix - rounding"
        scenario["windows"]["session:area"].append({"window_id": "window:third", "label": "Window 1a2b3c4d", "block_ids": ["block:third"]})
        scenario.update(titles={"block:third": "Docs - glossary"}, messages={"block:third": "glossary drafted"})
        scenario["windows"]["session:area"].append({"window_id": "window:mine", "label": "FIX-2", "block_ids": ["block:mine"]})
        scenario["status"].update({"block:third": ["idle"], "block:mine": ["working"]})
        self.write_scenario(scenario)
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding", "--pr", "example/billing#4")
        self.run_script("board.py", "report", "Billing", "FIX-1", "done", "tests pass")
        self.run_script("board.py", "track", "Billing", "FIX-2", "--title", "Refund email", "--needs", "Pick a refund email provider")
        self.run_script("board.py", "track", "Billing", "Feature", "--title", "Row labels")
        self.run_script("board.py", "track", "Billing", "FIX-3", "--title", "Card fees", "--done", "rule agreed", "--next", "waiting for a slot")
        stored = self.board()
        stored["windows"].append({"session_id": "session:area", "window_id": "window:gone", "label": "Closed by the user", "folder": "", "track": "", "adopted": True})
        self.board_path().write_text(json.dumps(stored))

    def busy_boards_scenario(self) -> None:
        areas = {
            "Tooling": [
                ("Bug fix - review trigger hits the review bot's rate limits", "blocked", "", False),
                ("Feature - compact orchestrator board", "working", "reading panel.py", False),
                ("Feature - auto-accept trust prompts for orchestrator tabs", "closed", "", False),
            ],
            "If you look at the team chat, it seems like there's somethi": [("Refactor - links-only images, storefront search, hardening roadmap", "working", "1 monitor still running", True)],
            "Storefront": [
                ("Investigation - slow checkout for one customer", "working", "1 shell still running", True),
                ("Spike - smarter search suggestions", "idle", "1 shell still running", True),
                ("Docs - glossary", "done", "glossary drafted", False),
                ("Bug fix - search ranking", "closed", "", False),
                ("Bug fix - cart totals", "done", "", False),
            ],
            "Infra": [("Chore - rotate deploy keys", "working", "", False), ("Chore - bump runners", "working", "", False), ("Chore - prune caches", "working", "", False), ("Chore - pin images", "done", "", False)],
        }
        scenario: dict = {"sessions": [], "windows": {}, "status": {}, "messages": {}}

        for index, (area, tabs) in enumerate(areas.items()):
            session = "session:" + str(index)
            scenario["sessions"].append({"session_id": session, "label": area})
            scenario["windows"][session] = []
            windows = []

            for number, (label, tab_state, message, adopted) in enumerate(tabs):
                window, block = "window:" + str(index) + "-" + str(number), "block:" + str(index) + "-" + str(number)
                windows.append({"session_id": session, "window_id": window, "label": label, "folder": "", "track": "" if adopted else label, "adopted": adopted})

                if tab_state != "closed":
                    scenario["windows"][session].append({"window_id": window, "label": label, "block_ids": [block]})
                    scenario["status"][block] = [tab_state]
                    scenario["messages"][block] = message

            stored = {"area": area, "windows": windows, "tracks": []}
            path = self.state / "agents" / "orchestrate" / "boards" / re.sub(r"[^a-z0-9]+", "-", area.lower()).strip("-") / "board.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(stored))

        self.write_scenario(scenario)
        self.busy_boards_tracks()

    def busy_boards_tracks(self) -> None:
        self.run_script("board.py", "track", "Tooling", "Bug fix - review trigger hits the review bot's rate limits", "--note", "needs you: throttle policy (settle and budget recommended) and the wording of the rule")
        self.run_script("board.py", "track", "Tooling", "Bug fix - close a finished track tab without retiring its area", "--note", "queued: sessions.py has no per-track close; close refuses a tracked tab and retire is area-wide")
        self.run_script("board.py", "track", "Storefront", "SHOP-31", "--title", "Search tags - Log a suggested alias for each new tag", "--pr", "example/storefront#105", "--note", "needs you: new or existing API key for the alias service in production")
        self.run_script("board.py", "track", "Storefront", "Docs - glossary", "--title", "Docs - glossary")
        self.run_script("board.py", "report", "Storefront", "Docs - glossary", "done", "glossary merged")
        self.run_script("board.py", "track", "Storefront", "Bug fix - search ranking", "--note", "queued: waiting for a slot")
        self.run_script("board.py", "track", "Storefront", "Bug fix - cart totals")
        self.run_script("board.py", "report", "Storefront", "Bug fix - cart totals", "failed", "tests fail on CI")
        storefront = self.state / "agents" / "orchestrate" / "boards" / "storefront" / "board.json"
        stored = json.loads(storefront.read_text())
        stored["retired"] = [{"session_id": "session:2", "window_id": "window:retired", "label": "Investigation - production errors after SHOP-30", "folder": "", "track": "Investigation - production errors after SHOP-30"}]
        storefront.write_text(json.dumps(stored))
        (self.config / "agents" / "orchestrate").write_text('intake jira https://tracker.example/browse "assignee = currentUser()"\n')

    def test_the_panel_gives_each_item_one_line_with_what_needs_you_first(self) -> None:
        self.busy_boards_scenario()
        width = 100

        lines = self.panel_at(width)

        self.assertTrue(lines[1].startswith(" Board  ● 3 need you  ◐ 6 working  ○ 1 idle  – 2 queued"), "\n".join(lines))
        self.assertEqual(
            self.panel_items(lines)[:8],
            [
                " ● Bug fix - cart totals               Storefront    needs you: tests fail on CI",
                " ● Search tags - Log a suggested…      Storefront    needs you: new or existing API key for the…",
                " ● Bug fix - review trigger hits the…  Tooling       needs you: throttle policy (settle and budget…",
                " ◐ Investigation - slow checkout for…  Storefront    you",
                " ◐ Feature - compact orchestrator…     Tooling       reading panel.py",
                " ◐ Refactor - links-only images…       If you look…  you",
                " ◐ Chore - rotate deploy keys          Infra",
                " ◐ Chore - bump runners                Infra",
            ],
            "\n".join(lines),
        )
        self.assertIn(" – Bug fix - search ranking            Storefront    tab closed        waiting for a slot", lines, "\n".join(lines))
        self.assertEqual(lines[-3:], ["", " ✓ 3 finished · ○ 1 of yours idle · watching jira not read yet", ""])
        self.assertLessEqual(max(len(line) for line in lines), width)

    def panel_at(self, width: int) -> list[str]:
        frame = subprocess.run([sys.executable, str(self.scripts / "panel.py"), "--once"], env={**self.environment, "COLUMNS": str(width)}, capture_output=True, text=True, check=False)
        self.assertEqual(frame.returncode, 0, frame.stderr)

        return frame.stdout.splitlines()

    def panel_items(self, lines: list[str]) -> list[str]:
        return [line for line in lines if re.match(r" [●◐○–] \D", line)]

    def test_the_panel_drops_zero_counts_rules_and_gaps_between_groups(self) -> None:
        self.open_tabs()
        self.write_scenario(self.tabs_scenario(["working"], ["working"]))

        lines = self.panel_at(100)

        self.assertRegex(lines[1], r"^ Board  ◐ 2 working +\d\d:\d\d$")
        self.assertEqual(len(self.panel_items(lines[3:5])), 2, "\n".join(lines))
        self.assertNotIn("─", "".join(lines))
        self.assertNotIn("quiet", "".join(lines))

    def test_the_panel_keeps_its_height_as_tasks_come_and_go(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})
        heights = []

        for number in range(1, 8):
            heights.append(len(self.panel_at(100)))
            self.run_script("board.py", "track", "Billing", "FIX-" + str(number), "--now", "rounding")

        self.assertEqual(heights, [12] * 7)
        self.assertEqual(len(self.panel_at(100)), 16)

    def test_the_board_refuses_progress_too_long_to_skim(self) -> None:
        refused = self.run_script("board.py", "track", "Billing", "FIX-1", "--now", "rounding every invoice line before the tax")
        kept = self.run_script("board.py", "track", "Billing", "FIX-1", "--done", "rule agreed", "--now", "rounding lines", "--next", "open the PR", "--needs", "Keep the card fee on refunds?")
        self.run_script("board.py", "track", "Billing", "FIX-1", "--now", "tests", "--needs", "")

        self.assertEqual(refused.returncode, 2)
        self.assertIn("argument --now: 42 characters is too long to skim, say it in 32 or fewer", refused.stderr)
        self.assertEqual(kept.returncode, 0, kept.stderr)
        self.assertEqual(self.run_script("board.py", "show").stdout, "Billing\n  FIX-1 | done: rule agreed; now: tests; next: open the PR\n")

    def test_a_note_from_before_the_short_fields_still_reads(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})
        notes = {"FIX-1": "Done: rule agreed; Now: rounding; Next: open the PR", "FIX-2": "needs you: pick a provider", "FIX-3": "waiting for a slot on the build machine today"}
        self.board_path().parent.mkdir(parents=True)
        self.board_path().write_text(json.dumps({"area": "Billing", "tracks": [{"id": track_id, "note": note} for track_id, note in notes.items()]}))
        self.run_script("board.py", "track", "Billing", "FIX-1", "--now", "tests")

        shown = self.run_script("board.py", "show")

        self.assertEqual(shown.stdout.splitlines()[1:], ["  FIX-1 | done: rule agreed; now: tests; next: open the PR", "  FIX-2 | needs you: pick a provider", "  FIX-3 | next: waiting for a slot on the build…"])

    def test_the_panel_lines_up_its_columns_and_drops_minor_ones_when_narrow(self) -> None:
        self.busy_boards_scenario()
        areas = ("Storefront", "Tooling", "If you look…", "Infra")

        wide, medium, narrow = self.panel_at(140), self.panel_at(100), self.panel_at(80)

        for width, lines in ((140, wide), (100, medium), (80, narrow)):
            starts = {line.index(area) for line in self.panel_items(lines) for area in areas if area in line}
            self.assertEqual(len(starts), 0 if width == 80 else 1, "\n".join(lines))
            self.assertLessEqual(max(len(line) for line in lines), width, "\n".join(lines))

        self.assertIn("SHOP-31 #105", "\n".join(wide))
        self.assertNotIn("SHOP-31", "\n".join(medium))
        self.assertEqual([lines[2].split() for lines in (wide, medium, narrow)], [["now", "next"]] * 3)

    def noted(self, *notes: str) -> dict[str, str]:
        self.run_script("board.py", "drop", "Billing", "FIX-1")

        for note in notes:
            written = self.run_script("board.py", "track", "Billing", "FIX-1", "--note", note)
            self.assertEqual(written.returncode, 0, written.stderr)

        track = self.board()["tracks"][0]

        return {name: track[name] for name in ("done", "now", "next", "needs") if track.get(name)}

    def test_a_note_says_everything_about_its_track(self) -> None:
        cases = {
            ("needs you: pick a provider", "Done: provider picked; Now: rounding; Next: open the PR"): {"done": "provider picked", "now": "rounding", "next": "open the PR"},
            ("Done: a; Now: b; Next: c", "Now: d"): {"now": "d"},
            ("Done: rule agreed; Now: waiting; Needs you: keep the fee on refunds?",): {"done": "rule agreed", "now": "waiting", "needs": "keep the fee on refunds?"},
            ("Next: rerun import; then open PR",): {"next": "rerun import; then open PR"},
            ("needs your call on the fee",): {"next": "needs your call on the fee"},
            ("Blocked on CI. Done: a; Now: b; Next: c",): {"done": "a", "now": "Blocked on CI; b", "next": "c"},
            ("Tests pass. Next: open the PR",): {"now": "Tests pass", "next": "open the PR"},
        }

        for notes, expected in cases.items():
            with self.subTest(notes=notes):
                self.assertEqual(self.noted(*notes), expected)

    def test_a_decision_is_never_cut_short_where_it_is_kept(self) -> None:
        decision = "either delete the 412 orphaned invoices from the old importer, or keep them and hide them; deleting cannot be undone"
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Fees")

        refused = self.run_script("board.py", "track", "Billing", "FIX-1", "--note", "needs you: " + decision)
        board = self.board()
        board["tracks"][0]["note"] = "needs you: " + decision
        self.board_path().write_text(json.dumps(board))
        self.run_script("board.py", "track", "Billing", "FIX-1", "--done", "importer read")

        self.assertEqual(refused.returncode, 2)
        self.assertIn("characters is too long to skim", refused.stderr)
        self.assertEqual(self.board()["tracks"][0]["needs"], decision)

    def test_newer_progress_replaces_an_older_report(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})

        for outcome, line in (("blocked", "Which provider should it use?"), ("done", "first pass green")):
            with self.subTest(outcome=outcome):
                self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Rounding", "--done", "fees read")
                self.run_script("board.py", "report", "Billing", "FIX-1", outcome, line)
                reported = "\n".join(self.panel_at(120))
                self.run_script("board.py", "track", "Billing", "FIX-1", "--done", "provider picked", "--now", "wiring it")
                after = "\n".join(self.panel_at(120))

                self.assertIn(line if outcome == "blocked" else "1 finished", reported)
                self.assertNotIn("need", after)
                self.assertRegex(after, "Rounding .*provider picked +wiring it")

    def test_a_question_about_reported_work_leaves_the_report_standing(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Rounding")
        shown = []

        for outcome in ("done", "blocked"):
            self.run_script("board.py", "report", "Billing", "FIX-1", outcome, "tests pass")

            for needs in ("Mark it Ready?", ""):
                self.run_script("board.py", "track", "Billing", "FIX-1", "--needs", needs)
                shown.append("\n".join(self.panel_at(120)))

                if outcome == "blocked" and needs:
                    page = self.written_brief().read_text()

        asked, answered, blocked, unblocked = shown
        self.assertIn("needs you: Mark it Ready?", asked)
        self.assertIn("1 finished", answered)
        self.assertIn("needs you: Mark it Ready?", blocked)
        self.assertNotIn("need", unblocked)
        self.assertEqual(self.brief_sections(page), {"Needs you": ["Mark it Ready? | Rounding | Billing"]})

    def test_the_panel_never_shrinks_while_its_rows_still_fit(self) -> None:
        code = "import itertools, panel; print(*itertools.accumulate((8, 4, 8, 12), lambda slots, rows: panel.steady_slots(rows, slots), initial=6))"

        sizes = subprocess.run([sys.executable, "-c", code], cwd=self.scripts, env=self.environment, capture_output=True, text=True, check=True).stdout

        self.assertEqual(sizes, "6 11 11 11 15\n")

    def test_the_panel_keeps_its_headings_over_short_texts_and_inside_the_pane(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Rounding", "--done", "CI", "--now", "QA", "--next", "PR")

        for width in range(30, 110, 7):
            lines = self.panel_at(width)
            self.assertLessEqual(max(len(line) for line in lines), width, "\n".join(lines))

        self.assertEqual([lines[2].index(name) for name in ("done", "now", "next")], [lines[3].index(text) for text in ("CI", "QA", "PR")], "\n".join(lines))

    def test_the_panel_shows_done_now_and_next_under_their_names(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {}})
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Rounding", "--done", "rule agreed", "--now", "rounding lines", "--next", "open the PR")

        lines = self.panel_at(100)

        self.assertEqual([lines[2].index(name) for name in ("done", "now", "next")], [lines[3].index(text) for text in ("rule agreed", "rounding lines", "open the PR")], "\n".join(lines))

    def test_the_panel_says_what_the_users_own_blocked_tab_waits_on(self) -> None:
        self.open_tabs()
        scenario = self.tabs_scenario(["working"], ["working"])
        scenario["windows"]["session:area"].append({"window_id": "window:mine", "label": "My spike", "block_ids": ["block:mine"]})
        scenario["status"]["block:mine"] = ["blocked"]
        scenario["messages"] = {"block:mine": "Allow edit to config.py?"}
        self.write_scenario(scenario)

        frame = self.run_script("panel.py", "--once")

        self.assertEqual(self.panel_items(frame.stdout.splitlines())[0], " ● My spike                    Billing         needs you: Allow edit to config.py?", frame.stdout)

    def test_the_panel_lists_a_tracked_tab_that_closed_without_reporting(self) -> None:
        self.open_tabs()
        scenario = self.tabs_scenario(["working"], ["working"])
        scenario["windows"]["session:area"].pop(0)
        self.write_scenario(scenario)
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding")

        frame = self.run_script("panel.py", "--once")

        self.assertTrue(frame.stdout.splitlines()[1].startswith(" Board  ◐ 1 working  ○ 1 idle"), frame.stdout)
        self.assertIn(" – Invoice rounding      Billing  FIX-1  now  tab closed", frame.stdout.splitlines(), frame.stdout)

    def test_the_panel_keeps_every_line_within_a_narrow_coloured_pane(self) -> None:
        self.busy_boards_scenario()
        styling = re.compile(r"\033\[[0-9;]*m")
        reader, writer = os.openpty()

        drawing = subprocess.Popen([sys.executable, str(self.scripts / "panel.py"), "--once"], env={**self.environment, "COLUMNS": "36"}, stdout=writer, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        os.close(writer)
        frame = self.read_terminal(reader)
        _, errors = drawing.communicate(timeout=10)

        self.assertEqual(drawing.returncode, 0, errors)
        self.assertIn("\033[1m\033[31mneeds you", frame)
        self.assertEqual([line for line in styling.sub("", frame).splitlines() if len(line) > 36], [])

    def restart(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(self.scripts / "restart.py"), "--poll-seconds", "0.05", "--settle-seconds", "0", *arguments], env={**self.environment, "REX_BLOCK": "block:own"}, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)

    def sends_after(self, count: int) -> list[str]:
        deadline = time.monotonic() + 10

        while time.monotonic() < deadline and sum(line.startswith("send") for line in self.calls.read_text().splitlines()) < count:
            time.sleep(0.05)

        return [line for line in self.calls.read_text().splitlines() if line.startswith("send")]

    def test_restart_clears_the_orchestrator_once_its_turn_ends_and_starts_it_again(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["working"]}})

        queued = self.restart("--prompt", "Start the orchestrator")
        time.sleep(0.5)
        early = self.sends_after(0)
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle"]}})

        self.assertEqual((queued.returncode, queued.stdout), (0, "restart queued: block:own clears its context once its turn ends, then gets its start prompt\n"), queued.stderr)
        self.assertEqual(early, [])
        self.assertEqual(self.sends_after(4), ["send -b block:own /clear", "send-key -b block:own enter", "send -b block:own Start the orchestrator", "send-key -b block:own enter"])

    def test_restart_starts_again_with_the_command_that_keeps_the_orchestrator_name(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle"]}})

        self.restart()

        self.assertRegex(self.sends_after(4)[2], "^send -b block:own /orchestrate ")

    def test_restart_waits_for_the_agent_itself_and_ignores_its_background_tasks(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["working", "working"]}, "messages": {"block:own": "1 shell still running"}})

        self.restart()
        time.sleep(0.5)
        early = self.sends_after(0)
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle", "working"]}})

        self.assertEqual(early, [])
        self.assertEqual(len(self.sends_after(4)), 4)

    def test_restart_holds_the_start_prompt_while_the_user_types_after_the_clear(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle"]}, "screen_after_clear": "\u276f\u00a0wait\n"})

        self.restart()
        cleared = self.sends_after(2)
        time.sleep(0.5)
        held = self.sends_after(2)
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle"]}})

        self.assertEqual((cleared, held), (["send -b block:own /clear", "send-key -b block:own enter"],) * 2)
        self.assertEqual(len(self.sends_after(4)), 4)

    def test_restart_waits_while_the_user_has_a_draft_and_ignores_the_dim_suggestion(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle"]}, "screens": {"block:own": "earlier\n\u276f\u00a0half a question\n"}})

        self.restart()
        time.sleep(0.5)
        early = self.sends_after(0)
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle"]}, "screens": {"block:own": "earlier\n\u276f\u00a0\x1b[0m\x1b[2mTry something\x1b[0m\n"}})

        self.assertEqual(early, [])
        self.assertEqual(len(self.sends_after(4)), 4)

    def test_restart_queues_one_waiter_and_stops_when_the_clear_is_not_typed(self) -> None:
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["working"]}, "refuse": ["send"]})

        self.restart()
        again = self.restart()
        self.write_scenario({"sessions": [], "windows": {}, "status": {"block:own": ["idle"]}, "refuse": ["send"]})
        log = self.state / "agents" / "orchestrate" / "restart.log"
        deadline = time.monotonic() + 10

        while time.monotonic() < deadline and not (log.exists() and "could not type" in log.read_text()):
            time.sleep(0.05)

        self.assertEqual(again.stdout, "restart already queued for block:own\n")
        self.assertEqual(self.sends_after(1), ["send -b block:own /clear"])
        self.assertIn("could not type /clear into block:own, so the context was kept", log.read_text())

    def test_restart_needs_to_run_in_a_rex_pane(self) -> None:
        refused = subprocess.run([sys.executable, str(self.scripts / "restart.py")], env={name: value for name, value in self.environment.items() if name != "REX_BLOCK"}, capture_output=True, text=True, check=False)

        self.assertEqual((refused.returncode, refused.stderr), (1, "restart: run it from the orchestrator's own Rex pane (REX_BLOCK is not set)\n"))

    def test_the_panel_shows_every_area_at_a_glance(self) -> None:
        self.panel_scenario()

        frame = self.run_script("panel.py", "--once")

        self.assertEqual(frame.returncode, 0, frame.stderr)
        lines = frame.stdout.splitlines()
        self.assertTrue(lines[1].startswith(" Board  ● 2 need you  ◐ 1 working  – 1 queued  "), frame.stdout)
        self.assertEqual(
            [lines[0], *lines[2:]],
            [
                "",
                "                                                 done         next",
                " ● Bug fix - rounding    Billing  FIX-1 #4  now  needs you: blocked",
                " ● Refund email          Billing  FIX-2     now  needs you: Pick a refund email provider",
                " ◐ Feature - row labels  Billing            now",
                " – Card fees             Billing  FIX-3     now  rule agreed  waiting for a slot",
                "",
                "",
                "",
                " ○ 1 of yours idle",
                "",
            ],
            frame.stdout,
        )
        self.assertEqual([window["window_id"] for window in self.board()["windows"]], ["window:first", "window:second", "window:gone"])

    def test_the_panel_lists_areas_with_urgent_work_first_within_each_group(self) -> None:
        self.open_tabs()
        scenario = self.tabs_scenario(["idle"], ["working"])
        scenario["sessions"].append({"session_id": "session:ops", "label": "Ops"})
        scenario["windows"]["session:ops"] = [
            {"window_id": "window:ops", "label": "OPS-1 disk alert", "block_ids": ["block:ops"]},
            {"window_id": "window:ops-two", "label": "OPS-2 cert renewal", "block_ids": ["block:ops-two"]},
        ]
        scenario["status"].update({"block:ops": ["blocked"], "block:ops-two": ["working"]})
        self.write_scenario(scenario)
        self.run_script("sessions.py", "status")

        frame = self.run_script("panel.py", "--once")

        items = [re.split(r"\s{2,}", line.strip())[:2] for line in self.panel_items(frame.stdout.splitlines())]
        self.assertEqual(items, [["● OPS-1 disk alert", "Ops"], ["◐ OPS-2 cert renewal", "Ops"], ["◐ Feature - row labels", "Billing"], ["○ Bug fix - invoice rounding", "Billing"]], frame.stdout)

    def test_the_panel_cuts_long_text_on_a_word_boundary(self) -> None:
        self.panel_scenario()

        frame = subprocess.run([sys.executable, str(self.scripts / "panel.py"), "--once"], env={**self.environment, "COLUMNS": "50"}, capture_output=True, text=True, check=False)

        self.assertEqual(
            self.panel_items(frame.stdout.splitlines()),
            [" ● Bug fix - rounding    needs you: blocked", " ● Refund email          needs you: Pick a refund…", " ◐ Feature - row labels", " – Card fees"],
            frame.stdout,
        )

    def test_the_panel_ends_with_what_the_orchestrator_watches(self) -> None:
        self.panel_scenario()
        (self.config / "agents" / "orchestrate").write_text('intake jira https://tracker.example/browse "assignee = currentUser()"\nintake github "author:@me"\nintake github "review-requested:@me"\nintake command production 60 "echo alert"\nintake command chat 30 "echo hello"\n')
        reads = self.state / "agents" / "orchestrate" / "intake" / "intake-reads.json"
        reads.parent.mkdir(parents=True, exist_ok=True)
        reads.write_text(json.dumps({"jira https://tracker.example/browse assignee = currentUser()": {"source": "jira", "read_at": time.time() - 150}, "command production": {"source": "production", "read_at": time.time()}}))

        frame = self.run_script("panel.py", "--once")

        lines = frame.stdout.splitlines()
        self.assertEqual(lines[-2:], [" ○ 1 of yours idle · watching jira 2m ago, github not read yet, production just now, chat not read yet", ""])

    def test_the_panel_fits_its_pane_and_stops_cleanly(self) -> None:
        self.open_tabs()
        self.write_scenario(self.tabs_scenario(["blocked"], ["working"]))
        narrow = {**self.environment, "COLUMNS": "20"}

        frame = subprocess.run([sys.executable, str(self.scripts / "panel.py"), "--once"], env=narrow, capture_output=True, text=True, check=False)
        drawing = subprocess.Popen([sys.executable, str(self.scripts / "panel.py")], env=narrow, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        time.sleep(1)
        drawing.terminate()
        _, errors = drawing.communicate(timeout=10)

        self.assertLessEqual(max(len(line) for line in frame.stdout.splitlines()), 20, frame.stdout)
        self.assertEqual((drawing.returncode, errors), (0, ""))

    def test_the_panel_redraws_at_once_when_its_pane_is_resized(self) -> None:
        self.open_tabs()
        self.write_scenario(self.tabs_scenario(["blocked"], ["working"]))
        reader, writer = os.openpty()
        fcntl.ioctl(writer, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 150, 0, 0))

        drawing = subprocess.Popen([sys.executable, str(self.scripts / "panel.py")], env=self.environment, stdout=writer, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        os.close(writer)
        reading = concurrent.futures.ThreadPoolExecutor().submit(self.read_terminal, reader)
        time.sleep(1)
        fcntl.ioctl(reader, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 90, 0, 0))
        drawing.send_signal(signal.SIGWINCH)
        time.sleep(1)
        drawing.terminate()
        drawing.communicate(timeout=10)
        output = reading.result(timeout=10)

        self.assertEqual(output.count("\x1b[H\x1b[2J"), 2, output)

    def test_the_panel_colours_its_frame_on_a_terminal(self) -> None:
        self.open_tabs()
        self.write_scenario(self.tabs_scenario(["blocked"], ["working"]))
        reader, writer = os.openpty()

        drawing = subprocess.Popen([sys.executable, str(self.scripts / "panel.py"), "--once"], env={**self.environment, "COLUMNS": "100"}, stdout=writer, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        os.close(writer)
        frame = self.read_terminal(reader)
        _, errors = drawing.communicate(timeout=10)

        self.assertEqual(drawing.returncode, 0, errors)
        self.assertIn(" \033[31m●\033[0m Bug fix - invoice rounding  \033[2mBilling\033[0m  \033[2mFIX-1\033[0m  \033[1m\033[31mneeds you: blocked\033[0m\r\n", frame)

    def test_the_panel_shows_a_tabs_ticket_before_its_track_is_recorded(self) -> None:
        self.open_tabs()
        self.write_scenario(self.tabs_scenario(["working"], ["working"]))

        frame = self.run_script("panel.py", "--once")

        self.assertIn(" ◐ Bug fix - invoice rounding  Billing  FIX-1", frame.stdout.splitlines())

    def test_the_panel_draws_on_a_terminal_that_reports_no_width(self) -> None:
        self.open_tabs()
        self.write_scenario(self.tabs_scenario(["blocked"], ["working"]))
        reader, writer = os.openpty()
        environment = {name: value for name, value in self.environment.items() if name not in ("COLUMNS", "LINES")}

        drawing = subprocess.Popen([sys.executable, str(self.scripts / "panel.py"), "--once"], env=environment, stdout=writer, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        os.close(writer)
        frame = self.read_terminal(reader)
        _, errors = drawing.communicate(timeout=10)

        self.assertEqual(drawing.returncode, 0, errors)
        self.assertIn(" \033[31m●\033[0m Bug fix - invoice rounding  \033[2mBilling\033[0m  \033[2mFIX-1\033[0m  \033[1m\033[31mneeds you: blocked\033[0m", frame)
        self.assertLessEqual(max(len(re.sub(r"\033\[[0-9;]*m", "", line)) for line in frame.splitlines()), len(" ● Bug fix - invoice rounding  Billing  FIX-1  needs you: blocked"), frame)

    def test_the_panel_leaves_colour_out_under_no_color(self) -> None:
        self.open_tabs()
        self.write_scenario(self.tabs_scenario(["blocked"], ["working"]))
        reader, writer = os.openpty()

        drawing = subprocess.Popen([sys.executable, str(self.scripts / "panel.py"), "--once"], env={**self.environment, "COLUMNS": "100", "NO_COLOR": "1"}, stdout=writer, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        os.close(writer)
        frame = self.read_terminal(reader)
        drawing.communicate(timeout=10)

        self.assertIn(" ● Bug fix - invoice rounding  Billing  FIX-1  needs you: blocked\r\n", frame)
        self.assertNotIn("\033[", frame)

    def test_the_panel_sizes_its_pane_to_its_steady_height(self) -> None:
        wanted = {"direction": "vertical", "before_block_id": "block:self", "after_block_id": "block:panel", "ratio": 0.667}

        for unseen, resizes in (([], [wanted]), (["block:panel"], [])):
            with self.subTest(unseen=unseen):
                self.tearDown()
                self.setUp()

                resized = self.resizes_while_drawing(unseen)

                self.assertEqual([json.loads(call.split("session.resize_pane ", 1)[1]) for call in resized], resizes, self.calls.read_text())

    def resizes_while_drawing(self, unseen: list[str]) -> list[str]:
        self.open_tabs()
        split = {"direction": "vertical", "ratio": 0.5, "before": {"block_id": "block:self"}, "after": {"block_id": "block:panel"}}
        self.write_scenario({**self.tabs_scenario(["blocked"], ["working"]), "view": {"windows": [{"layers": [{"layout": {"split": split}}]}]}, "rows": {"block:self": 18, "block:panel": 18}, "unseen": unseen})
        reader, writer = os.openpty()
        fcntl.ioctl(writer, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 150, 0, 0))

        drawing = subprocess.Popen([sys.executable, str(self.scripts / "panel.py")], env={**self.environment, "REX_BLOCK": "block:panel"}, stdout=writer, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
        os.close(writer)
        time.sleep(2)
        drawing.terminate()
        drawing.communicate(timeout=10)
        self.read_terminal(reader)

        return [call for call in self.calls.read_text().splitlines() if "session.resize_pane" in call]

    def test_the_panel_opens_once_below_the_orchestrator(self) -> None:
        self.write_scenario({
            "sessions": [{"session_id": "session:orchestrator", "label": "Orchestrator"}],
            "windows": {"session:orchestrator": [{"window_id": "window:self", "label": "Orchestrator", "block_ids": ["block:self"]}]},
            "status": {"block:self": ["working"]},
            "whoami": "window:self",
            "whoami_session": "session:orchestrator",
        })

        opened = self.run_script("panel.py", "open")
        again = self.run_script("panel.py", "open")

        self.assertEqual((opened.returncode, again.returncode), (0, 0), opened.stderr)
        splits = [call for call in self.calls.read_text().splitlines() if call.startswith("split ")]
        self.assertEqual(len(splits), 1)
        self.assertIn("--env XDG_CONFIG_HOME --env XDG_STATE_HOME", splits[0])
        self.assertIn("--focus=false", self.calls.read_text())
        self.assertIn("--split below", self.calls.read_text())

    def test_report_records_a_sessions_result_on_its_track(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding")

        reported = self.run_script("board.py", "report", "Billing", "FIX-1", "done", "tests pass,\n PR example/billing#4")
        unknown = self.run_script("board.py", "report", "Billing", "FIX-9", "done", "tests pass")
        unnamed = self.run_script("board.py", "report", "Reports", "FIX-1", "done", "tests pass")
        invalid = self.run_script("board.py", "report", "Billing", "FIX-1", "finished", "tests pass")

        self.assertEqual(reported.returncode, 0, reported.stderr)
        self.assertEqual(self.run_script("board.py", "show").stdout, "Billing\n  FIX-1 | Invoice rounding | done: tests pass, PR example/billing#4\n")
        self.assertEqual((unknown.returncode, unknown.stderr), (1, "no track FIX-9 on the Billing board\n"))
        self.assertEqual((unnamed.returncode, invalid.returncode), (1, 2))
        self.assertFalse((self.state / "agents" / "orchestrate" / "boards" / "reports").exists())

    def read_terminal(self, reader: int) -> str:
        output = b""

        try:
            while chunk := os.read(reader, 65536):
                output += chunk
        except OSError:
            pass

        os.close(reader)

        return output.decode()

    def watching(self, scenario: dict, *arguments: str) -> subprocess.Popen[str]:
        self.open_tabs()
        self.write_scenario(scenario)

        return subprocess.Popen(
            [sys.executable, str(self.scripts / "watch-sessions.py"), *arguments],
            env=self.environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
        )

    def tabs_scenario(self, first: list[str], second: list[str]) -> dict:
        windows = [
            {"window_id": "window:first", "label": "Bug fix - invoice rounding", "block_ids": ["block:first"]},
            {"window_id": "window:second", "label": "Feature - row labels", "block_ids": ["block:second"]},
        ]

        return {"sessions": [AREA_SESSION], "windows": {"session:area": windows}, "status": {"block:first": first, "block:second": second}}

    def test_the_watcher_wakes_when_a_tab_needs_the_orchestrator(self) -> None:
        for event_name in ("program_status_changed", "program_status_removed", "window_closed"):
            with self.subTest(event_name):
                scenario = {
                    **self.tabs_scenario(["working"], ["working"]),
                    "events": {"session:area": [event_name]},
                    "event_delay": 1.5,
                    "after_events": {"block:first": ["blocked"]},
                }
                self.board_path().unlink(missing_ok=True)

                watcher = self.watching(scenario, "--timeout", "20")
                output, errors = watcher.communicate(timeout=30)

                self.assertEqual((watcher.returncode, output), (0, "Billing | Bug fix - invoice rounding | blocked | FIX-1\n"), errors)

    def test_the_watcher_reports_a_tab_the_user_opens_while_it_waits(self) -> None:
        for event_name in ("window_created", "session_created"):
            with self.subTest(event_name):
                opened = {"window_id": "window:mine", "label": "FIX-9 - my work", "block_ids": ["block:mine"]}
                scenario = {
                    **self.tabs_scenario(["working"], ["working"]),
                    "events": {"server": [event_name]},
                    "event_delay": 1.5,
                    "after_events": {"block:mine": ["working"]},
                    "after_windows": {"session:area": [opened]},
                }
                self.board_path().unlink(missing_ok=True)

                watcher = self.watching(scenario, "--timeout", "20")
                output, errors = watcher.communicate(timeout=30)

                self.assertEqual((watcher.returncode, output), (0, "Billing | FIX-9 - my work | new tab | user's tab\n"), errors)

    def test_the_watcher_reports_a_tab_already_open_when_it_starts(self) -> None:
        scenario = self.tabs_scenario(["working"], ["working"])
        scenario["windows"]["session:area"].append({"window_id": "window:mine", "label": "FIX-9 - my work", "block_ids": ["block:mine"]})
        scenario["status"]["block:mine"] = ["working"]

        watcher = self.watching(scenario, "--timeout", "5")
        output, errors = watcher.communicate(timeout=30)

        self.assertEqual((watcher.returncode, output), (0, "Billing | FIX-9 - my work | new tab | user's tab\n"), errors)

    def test_the_watcher_ignores_events_that_do_not_change_a_state(self) -> None:
        scenario = {**self.tabs_scenario(["working"], ["working"]), "events": {"session:area": ["pwd_changed"]}, "event_delay": 1, "after_events": {"block:first": ["blocked"]}}

        watcher = self.watching(scenario, "--timeout", "4")
        output, errors = watcher.communicate(timeout=30)

        self.assertEqual((watcher.returncode, output), (3, "no change within 4s\n"), errors)

    def test_the_watcher_wakes_when_a_session_reports_its_result(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1")
        watcher = self.watching(self.tabs_scenario(["working"], ["working"]), "--timeout", "20")

        self.run_script("board.py", "report", "Billing", "FIX-1", "blocked", "needs a product decision on rounding")
        output, errors = watcher.communicate(timeout=30)
        again = self.run_script("watch-sessions.py", "--timeout", "3")

        self.assertEqual((watcher.returncode, output), (0, "Billing | FIX-1 | blocked: needs a product decision on rounding\n"), errors)
        self.assertEqual((again.returncode, again.stdout), (3, "no change within 3s\n"))

    def test_the_watcher_stays_quiet_while_agents_keep_working(self) -> None:
        scenario = {**self.tabs_scenario(["working"], []), "events": {"session:area": ["program_status_changed"]}, "foreground": {"block:second": "npm"}}

        watcher = self.watching(scenario, "--timeout", "3")
        output, errors = watcher.communicate(timeout=30)

        self.assertEqual((watcher.returncode, output), (3, "no change within 3s\n"), errors)

    def test_the_watcher_reports_each_new_state_once_even_from_before_it_started(self) -> None:
        first = self.watching(self.tabs_scenario(["idle"], ["working"]), "--timeout", "3")
        reported, _ = first.communicate(timeout=30)
        again = self.run_script("watch-sessions.py", "--timeout", "3")
        self.write_scenario(self.tabs_scenario(["working"], ["working"]))
        working = self.run_script("watch-sessions.py", "--timeout", "3")
        self.write_scenario(self.tabs_scenario(["idle"], ["working"]))
        idle_again = self.run_script("watch-sessions.py", "--timeout", "3")

        self.assertEqual(reported, "Billing | Bug fix - invoice rounding | idle | FIX-1\n")
        self.assertEqual((again.returncode, working.returncode), (3, 3))
        self.assertEqual(idle_again.stdout, "Billing | Bug fix - invoice rounding | idle | FIX-1\n")

    def test_the_watcher_reports_a_new_block_after_the_last_one_was_answered(self) -> None:
        scenario = {**self.tabs_scenario(["blocked"], ["working"]), "stamps": {"block:first": "2026-12-10T09:00:00+10:00"}}
        first = self.watching(scenario, "--timeout", "3")
        reported, _ = first.communicate(timeout=30)
        same = self.run_script("watch-sessions.py", "--timeout", "3")
        self.write_scenario({**scenario, "stamps": {"block:first": "2026-12-10T09:05:00+10:00"}})
        blocked_again = self.run_script("watch-sessions.py", "--timeout", "3")

        self.assertEqual(reported, "Billing | Bug fix - invoice rounding | blocked | FIX-1\n")
        self.assertEqual(same.returncode, 3)
        self.assertEqual(blocked_again.stdout, "Billing | Bug fix - invoice rounding | blocked | FIX-1\n")

    def test_the_watcher_ignores_a_busy_neighbour_pane_while_a_tab_stays_blocked(self) -> None:
        scenario = self.tabs_scenario(["blocked"], ["working"])
        scenario["windows"]["session:area"][0]["block_ids"].append("block:neighbour")
        scenario = {**scenario, "status": {**scenario["status"], "block:neighbour": ["working"]}, "stamps": {"block:first": "2026-12-10T09:00:00+10:00", "block:neighbour": "2026-12-10T09:01:00+10:00"}}
        first = self.watching(scenario, "--timeout", "3")
        first.communicate(timeout=30)
        self.write_scenario({**scenario, "stamps": {**scenario["stamps"], "block:neighbour": "2026-12-10T09:02:00+10:00"}})

        still_blocked = self.run_script("watch-sessions.py", "--timeout", "3")

        self.assertEqual((still_blocked.returncode, still_blocked.stdout), (3, "no change within 3s\n"))

    def test_the_watcher_follows_a_tab_rex_moved_instead_of_calling_it_closed(self) -> None:
        scenario = self.tabs_scenario(["working"], ["working"])
        scenario["sessions"].append({"session_id": "session:other", "label": "Billing"})
        scenario["windows"]["session:other"] = []
        moved = scenario["windows"]["session:area"][0]
        scenario.update(events={"session:area": ["window_closed"]}, event_delay=1.5, after_events={"block:first": ["idle"]}, after_gone=["window:first"], after_windows={"session:other": [moved]})

        watcher = self.watching(scenario, "--timeout", "20")
        output, errors = watcher.communicate(timeout=30)

        again = self.run_script("watch-sessions.py", "--timeout", "3")

        self.assertEqual((watcher.returncode, output), (0, "Billing | Bug fix - invoice rounding | idle | FIX-1\n"), errors)
        self.assertEqual((again.returncode, again.stdout), (3, "no change within 3s\n"), again.stderr)
        self.assertEqual(self.board()["windows"][0]["session_id"], "session:other")

    def test_the_watcher_still_reports_a_tab_the_user_closes_while_it_waits(self) -> None:
        scenario = self.tabs_scenario(["working"], ["working"])
        scenario.update(events={"session:area": ["window_closed"]}, event_delay=1.5, after_events={"block:first": ["working"]}, after_gone=["window:second"])
        self.open_tabs()
        board = self.board()
        board["windows"][1]["adopted"] = True
        self.board_path().write_text(json.dumps(board))
        self.write_scenario(scenario)

        closed = self.run_script("watch-sessions.py", "--timeout", "20")

        self.assertEqual((closed.returncode, closed.stdout), (0, "Billing | Feature - row labels | closed | user's tab\n"), closed.stderr)

    def quiet_scenario(self) -> dict:
        scenario = self.tabs_scenario(["working"], ["working"])
        scenario["windows"]["session:area"].append({"window_id": "window:mine", "label": "FIX-9 - my work", "block_ids": ["block:mine"]})
        scenario["status"]["block:mine"] = ["working"]
        scenario["sessions"].append({"session_id": "session:other", "label": "Billing"})
        scenario["windows"]["session:other"] = []
        scenario["pull_requests"] = {"example/billing#4": {"headRefOid": "a" * 40}, "example/billing#5": {"headRefOid": "b" * 40}}
        scenario["users"] = {"sonarqubecloud[bot]": {"login": "sonarqubecloud[bot]", "type": "Bot"}, "coderabbitai[bot]": {"login": "coderabbitai[bot]", "type": "Bot"}}

        return scenario

    def quiet_board(self) -> None:
        self.open_tabs()
        board = self.board()
        mine = {"session_id": "session:area", "window_id": "window:mine", "label": "FIX-9 - my work", "folder": str(self.repository), "track": "", "adopted": True}
        board["windows"] = [{**window, "session_id": "session:area"} for window in board["windows"]] + [mine]
        self.board_path().write_text(json.dumps(board))

    def fresh_quiet_state(self, scenario: dict) -> None:
        shutil.rmtree(self.state, ignore_errors=True)
        self.quiet_board()
        self.write_scenario(scenario)
        self.run_script("board.py", "track", "Billing", "Review - Fix rounding", "--pr", "example/billing#5")

    def quiet_filter(self, entries: list[tuple[str, str]]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.scripts / "quiet-loop.py"), "filter"],
            env=self.environment,
            input="".join(source + "\t" + line + "\n" for source, line in entries),
            capture_output=True,
            text=True,
            check=False,
        )

    def brief_written_today(self) -> None:
        self.brief_written_on(datetime.date.today())

    def brief_written_on(self, day: datetime.date) -> None:
        briefs = self.state / "agents" / "orchestrate" / "briefs"
        briefs.mkdir(parents=True, exist_ok=True)
        (briefs / ("brief-" + day.isoformat() + "-0705.html")).write_text("<p>brief</p>")

    def test_the_quiet_loop_prints_nothing_for_what_needs_no_one(self) -> None:
        pull = "example/billing#4: "
        url = "https://github.com/example/billing/pull/4"
        today = datetime.date.today().isoformat()
        moved = self.quiet_scenario()
        moved["windows"]["session:other"] = [moved["windows"]["session:area"].pop(0)]
        cases = {
            "a watcher timeout": [("sessions", "no change within 300s"), ("pr", "watch-prs: no event within 10m")],
            "a user's tab turning done": [("sessions", "Billing | FIX-9 - my work | done | user's tab")],
            "a user's tab turning idle": [("sessions", "Billing | FIX-9 - my work | idle | user's tab")],
            "a user's tab turning working": [("sessions", "Billing | FIX-9 - my work | working | user's tab")],
            "a user's new tab": [("sessions", "Billing | FIX-9 - my work | new tab | user's tab")],
            "a user's tab closing": [("sessions", "Billing | FIX-9 - my work | closed | user's tab")],
            "a tab Rex only moved": [("sessions", "Billing | Bug fix - invoice rounding | closed | FIX-1")],
            "a GitHub issue from intake": [("intake", "github | Rounding is off | https://github.com/example/billing/issues/7")],
            "what the PR watcher did itself": [
                ("pr", pull + "requested a review with @coderabbitai review on aaaaaaa"),
                ("pr", pull + "resolved coderabbitai's thread on app.py: it reviewed aaaaaaa with no actionable comments " + url + "#discussion_r1"),
                ("pr", "nothing left to watch: every pull request is merged or closed"),
                ("pr", pull + "reopened the thread on app.py: a comment arrived while it was being resolved"),
            ],
            "the brief before 7am": [("tick", today + "T06:30:00+10:00")],
            "the brief once it is written": [("tick", today + "T07:05:00+10:00")],
        }
        first_reports = {
            "a bot summary posted again": [("pr", pull + "comment by sonarqubecloud " + url + "#issuecomment-" + str(number)) for number in range(1, 6)],
            "a bot comment edited": [("pr", pull + "comment by coderabbitai " + url + "#issuecomment-9")] * 2,
            "a human comment edited": [("pr", pull + "comment by alice " + url + "#issuecomment-8")] * 2,
            "a PR event on the same head": [("pr", pull + "check failed: tests (failure) " + url + "/checks?check_run_id=1"), ("pr", pull + "check failed: tests (failure) " + url + "/checks?check_run_id=2")],
            "a bot review on the same head": [("pr", pull + "review comment by coderabbitai on app.py " + url + "#discussion_r" + str(number)) for number in range(1, 4)],
            "a bot's other kinds of feedback on the same head": [("pr", pull + text + url + "#bot-" + text[0]) for text in ("review (commented) by coderabbitai ", "comment by coderabbitai ", "unresolved thread by coderabbitai on app.py ")],
            "the brief due twice": [("tick", today + "T07:05:00+10:00"), ("tick", today + "T07:10:00+10:00")],
        }
        first_batch = {name: 1 for name in first_reports}
        first_reports["a source failing again"] = [("failed", "intake: acli failed")] * 4
        first_batch["a source failing again"] = 3
        reviewed = "example/billing#5: "
        cases["a comment on a PR under review"] = [("pr", reviewed + "comment by bob https://github.com/example/billing/pull/5#issuecomment-1")]
        cases["a PR under review turning green"] = [("pr", reviewed + "green: checks passed and reviews settled")]

        for name, entries in {**cases, **first_reports}.items():
            with self.subTest(name):
                self.fresh_quiet_state(moved if name == "a tab Rex only moved" else self.quiet_scenario())
                self.brief_written_today() if name == "the brief once it is written" else None
                first = self.quiet_filter(entries[: first_batch[name]]) if name in first_reports else None
                filtered = self.quiet_filter(entries[first_batch[name] :] if first else entries)

                self.assertEqual((filtered.returncode, filtered.stdout), (0, ""), filtered.stderr)
                self.assertEqual(len(first.stdout.splitlines()) if first else 1, 1, first and first.stderr)

    def tab_lines_that_need_someone(self) -> dict[str, list[tuple[str, str]]]:
        cases = {
            "an orchestrator tab blocked": "Billing | Bug fix - invoice rounding | blocked | FIX-1",
            "an orchestrator tab error": "Billing | Bug fix - invoice rounding | error | FIX-1",
            "an orchestrator tab done": "Billing | Bug fix - invoice rounding | done | FIX-1",
            "an orchestrator tab idle": "Billing | Feature - row labels | idle",
            "an orchestrator tab with no agent": "Billing | Feature - row labels | no agent",
            "an orchestrator tab closed for real": "Billing | Bug fix - invoice rounding | closed | FIX-1",
            "a session's report": "Billing | FIX-1 | done: tests pass | branch fix/invoice-rounding",
            "a user's tab blocked": "Billing | FIX-9 - my work | blocked | user's tab",
            "a user's tab error": "Billing | FIX-9 - my work | error | user's tab",
        }

        return {name: [("sessions", line)] for name, line in cases.items()}

    def test_the_quiet_loop_prints_one_line_for_each_thing_that_needs_someone(self) -> None:
        pull = "example/billing#4: "
        url = "https://github.com/example/billing/pull/4"
        today = datetime.date.today().isoformat()
        closed = self.quiet_scenario()
        closed["windows"]["session:area"].pop(0)
        entries = self.tab_lines_that_need_someone()
        entries.update(
            {
                "a new Jira ticket": [("intake", "jira | FIX-12 To Do | Invoice totals | https://example.atlassian.net/browse/FIX-12")],
                "a production signal": [("intake", "alerts | 500s on /checkout since 09:10")],
                "a GitHub pull request from intake": [("intake", "github | Fix rounding | https://github.com/example/billing/pull/9")],
                "a failed check": [("pr", pull + "check failed: tests (failure) " + url + "/checks")],
                "a conflict": [("pr", pull + "merge conflict with the base branch")],
                "a human review": [("pr", pull + "review (changes_requested) by alice " + url + "#pullrequestreview-1")],
                "a human comment": [("pr", pull + "comment by alice " + url + "#issuecomment-1")],
                "a human's second comment on the same head": [("pr", pull + "comment by alice " + url + "#issuecomment-2")],
                "a merge": [("pr", pull + "merged")],
                "a close": [("pr", pull + "closed")],
                "a green Draft": [("pr", pull + "green: checks passed and reviews settled; still a Draft, so ask the user whether to mark it Ready")],
                "a green merge-allowed PR": [("pr", pull + "green: checks passed and reviews settled; the repository is merge-allowed, so mark it Ready and merge it")],
                "the brief due": [("tick", today + "T07:05:00+10:00")],
                "a source failing three times": [("failed", "intake: acli failed")] * 3,
                "a PR under review merging": [("pr", "example/billing#5: merged")],
                "a thread reopened after its comment was reported": [("pr", pull + "unresolved thread by alice on app.py " + url + "#discussion_r7")],
            }
        )

        composed = {"tick": "brief due: run brief.py --once-a-day", "failed": "intake failed 3 times in a row: acli failed"}
        earlier_lines = {
            "a human's second comment on the same head": ("pr", pull + "comment by alice " + url + "#issuecomment-1"),
            "a thread reopened after its comment was reported": ("pr", pull + "review comment by alice on app.py " + url + "#discussion_r7"),
        }

        for name, fed in entries.items():
            with self.subTest(name):
                self.fresh_quiet_state(closed if name == "an orchestrator tab closed for real" else self.quiet_scenario())
                earlier = self.quiet_filter([earlier_lines[name]]) if name in earlier_lines else None
                filtered = self.quiet_filter(fed)

                self.assertEqual((filtered.returncode, filtered.stdout), (0, composed.get(fed[0][0], fed[-1][1]) + "\n"), filtered.stderr)
                self.assertEqual(earlier.stdout.count("\n") if earlier else 1, 1)

    def test_the_quiet_loop_reports_a_close_it_could_not_confirm_once_rex_answers(self) -> None:
        self.quiet_board()
        unreachable = {**self.quiet_scenario(), "fail": True}
        self.write_scenario(unreachable)
        held = self.quiet_filter([("sessions", "Billing | Bug fix - invoice rounding | closed | FIX-1")])
        closed = self.quiet_scenario()
        closed["windows"]["session:area"].pop(0)
        self.write_scenario(closed)
        confirmed = self.quiet_filter([("tick", datetime.date.today().isoformat() + "T06:00:00+10:00")])
        again = self.quiet_filter([("tick", datetime.date.today().isoformat() + "T06:01:00+10:00")])

        self.assertEqual((held.stdout, confirmed.stdout, again.stdout), ("", "Billing | Bug fix - invoice rounding | closed | FIX-1\n", ""))

    def test_what_the_quiet_loop_keeps_quiet_stays_in_its_log_and_off_the_board(self) -> None:
        self.quiet_board()
        self.write_scenario(self.quiet_scenario())
        self.quiet_filter([("sessions", "Billing | FIX-9 - my work | done | user's tab")])

        shown = self.run_script("panel.py", "--once")
        logged = json.loads((self.state / "agents" / "orchestrate" / "quiet-loop" / "log.json").read_text())["lines"]

        self.assertEqual([entry["line"] for entry in logged], ["Billing | FIX-9 - my work | done | user's tab"])
        self.assertNotIn("user's tab", shown.stdout)

    def test_the_quiet_loop_runs_until_its_deadline_and_prints_only_what_needs_someone(self) -> None:
        scenario = self.tabs_scenario(["blocked"], ["working"])
        self.open_tabs()
        self.write_scenario(scenario)
        self.brief_written_today()

        looped = self.run_script("quiet-loop.py", "--deadline", "4")

        self.assertEqual((looped.returncode, looped.stdout), (0, "Billing | Bug fix - invoice rounding | blocked | FIX-1\n"), looped.stderr)

    def looped_with_arrange_failing(self, failing_runs: str) -> subprocess.CompletedProcess[str]:
        shutil.rmtree(self.state, ignore_errors=True)
        runs = self.root / "arrange-runs"
        runs.write_text("")
        (self.scripts / "watch-sessions.py").write_text("print('no change within 0s')\n")
        arrange = "import pathlib, sys\nruns = pathlib.Path(sys.argv[1])\ncount = len(runs.read_text())\nruns.write_text(runs.read_text() + 'x')\n"
        arrange += "if str(count) in sys.argv[2].split(','):\n    print('arrange.py: could not list Rex sessions', file=sys.stderr)\n    sys.exit(1)\n"
        (self.scripts / "arrange.py").write_text(arrange.replace("sys.argv[1]", repr(str(runs))).replace("sys.argv[2]", repr(failing_runs)))
        self.brief_written_today()

        return self.run_script("quiet-loop.py", "--deadline", "4")

    def test_the_quiet_loop_reports_a_source_failing_only_when_it_fails_in_a_row(self) -> None:
        separate = self.looped_with_arrange_failing("0,2,4")
        in_a_row = self.looped_with_arrange_failing(",".join(str(run) for run in range(100)))

        self.assertEqual((separate.returncode, separate.stdout), (0, ""), separate.stderr)
        self.assertEqual((in_a_row.returncode, in_a_row.stdout), (0, "arrange failed 3 times in a row: could not list Rex sessions\n"), in_a_row.stderr)

    def coming_monday(self) -> datetime.date:
        today = datetime.date.today()

        return today + datetime.timedelta(days=7 - today.weekday())

    def work_settings(self, hours: str, *days_off: datetime.date) -> None:
        listed = self.config / "agents" / "my days off"
        listed.write_text("# leave and holidays\n\n" + "".join(day.isoformat() + " Public holiday\n" for day in days_off))
        (self.config / "agents" / "orchestrate").write_text(hours + "\ndays-off " + shlex.quote(str(listed)) + " # shared with the loops\n")

    def looped_at(self, day: datetime.date, clock: str, deadline: str = "4") -> subprocess.CompletedProcess[str]:
        shifted_clock = r'''import datetime
import runpy
import sys

script, moment, *arguments = sys.argv[1:]
real = datetime.datetime
offset = real.fromisoformat(moment) - real.now()


class Shifted(real):
    @classmethod
    def now(cls, timezone=None):
        return super().now(timezone) + offset


datetime.datetime = Shifted
sys.argv = [script, *arguments]
runpy.run_path(script, run_name="__main__")
'''

        return subprocess.run(
            [sys.executable, "-c", shifted_clock, str(self.scripts / "quiet-loop.py"), day.isoformat() + "T" + clock, "--deadline", deadline],
            env=self.environment,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )

    def paused_line(self, opens: datetime.date, clock: str, cron_time: str) -> str:
        return "outside work hours until " + opens.strftime("%A ") + opens.isoformat() + " " + clock + " | wake-up cron " + cron_time + " " + str(opens.day) + " " + str(opens.month) + " *\n"

    def test_the_quiet_loop_runs_inside_work_hours_and_whenever_none_are_set(self) -> None:
        monday = self.coming_monday()
        saturday = monday + datetime.timedelta(days=5)
        blocked = "Billing | Bug fix - invoice rounding | blocked | FIX-1\n"
        cases = {
            "a weekday inside hours": ("work-hours 08:30 17:00", monday, "12:00:00"),
            "the minute work hours start": ("work-hours 08:30 17:00", monday, "08:30:00"),
            "a weekend with no work hours set": ("", saturday, "22:00:00"),
        }

        for name, (hours, day, clock) in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.state, ignore_errors=True)
                self.open_tabs()
                self.write_scenario(self.tabs_scenario(["blocked"], ["working"]))
                self.work_settings(hours, saturday)
                self.brief_written_on(day)

                looped = self.looped_at(day, clock)

                self.assertEqual((looped.returncode, looped.stdout), (0, blocked), looped.stderr)

    def test_the_quiet_loop_starts_nothing_outside_work_hours_and_says_when_to_wake(self) -> None:
        monday = self.coming_monday()
        tuesday, friday, saturday = (monday + datetime.timedelta(days=days) for days in (1, 4, 5))
        next_monday, next_tuesday = (monday + datetime.timedelta(days=days) for days in (7, 8))
        hours = "work-hours 08:30 17:00"
        cases = {
            "before work": (hours, [], monday, "06:00:00", self.paused_line(monday, "08:30", "31 8")),
            "a weekday evening": (hours, [], monday, "20:00:00", self.paused_line(tuesday, "08:30", "31 8")),
            "the minute work hours end": (hours, [], monday, "17:00:00", self.paused_line(tuesday, "08:30", "31 8")),
            "a Friday evening": (hours, [], friday, "20:00:00", self.paused_line(next_monday, "08:30", "31 8")),
            "a weekend": (hours, [], saturday, "12:00:00", self.paused_line(next_monday, "08:30", "31 8")),
            "a day off": (hours, [monday], monday, "12:00:00", self.paused_line(tuesday, "08:30", "31 8")),
            "a weekend before a day off": (hours, [next_monday], saturday, "12:00:00", self.paused_line(next_tuesday, "08:30", "31 8")),
            "a wake-up that cron could fire early": ("work-hours 08:59 17:00", [], monday, "06:00:00", self.paused_line(monday, "08:59", "1 9")),
        }
        self.open_tabs()
        self.write_scenario({**self.tabs_scenario(["blocked"], ["working"]), "acli": []})
        calls = self.calls.read_text()
        board = self.board()

        for name, (setting, days_off, day, clock, expected) in cases.items():
            with self.subTest(name):
                self.work_settings(setting + '\nintake jira https://tracker.example/browse "assignee = currentUser()"', *days_off)

                looped = self.looped_at(day, clock)

                self.assertEqual((looped.returncode, looped.stdout), (0, expected), looped.stderr)
                self.assertEqual((self.calls.read_text(), self.board()), (calls, board))

    def test_the_quiet_loop_stops_its_watchers_when_work_hours_end(self) -> None:
        monday = self.coming_monday()
        watcher = self.root / "watcher-pid"
        (self.scripts / "watch-sessions.py").write_text("import os, pathlib, time\npathlib.Path(" + repr(str(watcher)) + ").write_text(str(os.getpid()))\ntime.sleep(120)\n")
        self.work_settings("work-hours 08:30 17:00")
        self.brief_written_on(monday)

        looped = self.looped_at(monday, "16:59:57", "50")

        self.assertEqual((looped.returncode, looped.stdout), (0, self.paused_line(monday + datetime.timedelta(days=1), "08:30", "31 8")), looped.stderr)
        self.assertRaises(ProcessLookupError, os.kill, int(watcher.read_text()), 0)

    def test_the_first_loop_of_a_work_day_reports_what_happened_while_paused(self) -> None:
        monday = self.coming_monday()
        tuesday = monday + datetime.timedelta(days=1)
        ticket = {"key": "FIX-2", "fields": {"summary": "Refund email", "status": {"name": "To Do"}}}
        self.open_tabs()
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding")
        self.write_scenario({**self.tabs_scenario(["working"], ["working"]), "acli": []})
        self.work_settings('work-hours 08:30 17:00\nintake jira https://tracker.example/browse "assignee = currentUser()"')
        self.brief_written_on(monday)
        working = self.looped_at(monday, "16:00:00")
        self.write_scenario({**self.tabs_scenario(["blocked"], ["working"]), "acli": [ticket]})
        self.run_script("board.py", "report", "Billing", "FIX-1", "done", "tests pass")

        paused = self.looped_at(monday, "20:00:00")
        resumed = self.looped_at(tuesday, "08:31:00")

        self.assertEqual((working.returncode, working.stdout), (0, ""), working.stderr)
        self.assertEqual((paused.returncode, paused.stdout), (0, self.paused_line(tuesday, "08:30", "31 8")), paused.stderr)
        self.assertEqual(
            sorted(resumed.stdout.splitlines()),
            [
                "Billing | Bug fix - invoice rounding | blocked | FIX-1",
                "Billing | FIX-1 | done: tests pass",
                "brief due: run brief.py --once-a-day",
                "jira | FIX-2 To Do | Refund email | https://tracker.example/browse/FIX-2",
            ],
            resumed.stderr,
        )

    def test_the_quiet_loop_reports_malformed_work_hours_instead_of_guessing(self) -> None:
        monday = self.coming_monday()
        bad_days = self.config / "agents" / "bad-days"
        bad_days.write_text(monday.isoformat() + " Holiday\nChristmas\n")
        hours_usage = "work-hours needs <HH:MM> <HH:MM>, the start before the end"
        good = "work-hours 08:30 17:00\n"
        missing = str(self.config / "missing")
        cases = {
            "no end": ("work-hours 08:30\n", "line 1: " + hours_usage),
            "no such time": ("work-hours 08:30 25:00\n", "line 1: " + hours_usage),
            "a bare hour": ("work-hours 9 17\n", "line 1: " + hours_usage),
            "an end before its start": ("work-hours 17:00 08:30\n", "line 1: " + hours_usage),
            "an unclosed quote": ("work-hours 08:30 '17:00\n", "line 1: " + hours_usage),
            "two work-hours lines": (good + good, "line 2: work-hours is already set on an earlier line"),
            "a colon after the name": ("work-hours: 08:30 17:00\n", "line 1: unknown setting work-hours:, did you mean work-hours"),
            "a space in the name": ("work hours 08:30 17:00\n", "line 1: unknown setting work, did you mean work-hours"),
            "a space in days-off": (good + "days off ~/days-off\n", "line 2: unknown setting days, did you mean days-off"),
            "a capitalised name": ("Work-Hours 08:30 17:00\n", "line 1: unknown setting Work-Hours, did you mean work-hours"),
            "a misspelled days-off": (good + "day_off ~/days-off\n", "line 2: unknown setting day_off, did you mean days-off"),
            "no days-off path": (good + "days-off\n", "line 2: days-off needs <path>"),
            "a missing days-off file": (good + "days-off " + missing + "\n", "line 2: could not read " + missing),
            "a days-off file with a bad date": (good + "days-off " + str(bad_days) + "\n", "line 2: " + str(bad_days) + " line 2 does not start with YYYY-MM-DD"),
        }
        self.open_tabs()
        calls = self.calls.read_text()

        for name, (settings, problem) in cases.items():
            with self.subTest(name):
                (self.config / "agents" / "orchestrate").write_text(settings)

                looped = self.looped_at(monday, "12:00:00")

                self.assertEqual((looped.returncode, looped.stdout), (1, "not running, fix " + str(self.config / "agents" / "orchestrate") + ": " + problem + "\n"), looped.stderr)
                self.assertEqual(self.calls.read_text(), calls)

    def test_notify_needs_a_rex_pane_and_a_title(self) -> None:
        environment = {name: value for name, value in self.environment.items() if name != "REX_BLOCK"}
        outside = subprocess.run([sys.executable, str(self.scripts / "notify.py"), "Billing", "FIX-1 is blocked"], env=environment, capture_output=True, text=True, check=False)
        untitled = self.run_script("notify.py", " ", "FIX-1 is blocked")

        self.assertEqual((outside.returncode, outside.stderr), (1, "notify: not in a Rex pane, so no notification was sent\n"))
        self.assertEqual(untitled.returncode, 2)

    def test_boards_stay_in_the_state_folder(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding")
        self.open_tabs()

        self.assertTrue(self.board_path().is_file())
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.install.rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
