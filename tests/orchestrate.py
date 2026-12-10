#!/usr/bin/env python3
"""Tests for the orchestrate skill's boards and repository sessions, against a stubbed rex."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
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
    scenario["windows"].setdefault(session, []).append({"window_id": "window:added", "label": label, "block_ids": ["block:added"]})
    scenario_path.write_text(json.dumps(scenario))
    print(json.dumps({"window_id": "window:added", "block_ids": ["block:added"]}))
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
    session = option("-s")
    time.sleep(scenario.get("event_delay", 0))
    if scenario.get("after_events"):
        scenario["status"].update(scenario.pop("after_events"))
        scenario_path.write_text(json.dumps(scenario))
    for name in scenario.get("events", {}).get(session, []):
        block_event = {"type": "block_event", "payload": {"name": name, "block_id": "block:first"}}
        event = {"type": "session_event", "payload": {"event": block_event if name.startswith("program_") else {"type": name, "payload": {}}}}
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
        {"window_id": window["window_id"], "label": window["label"], "layers": [{"blocks": [{"block_id": block} for block in window["block_ids"]]}]}
        for window in scenario["windows"][session]
    ]
    print(json.dumps({"session_id": session, "windows": windows}))
elif arguments[:2] == ["block", "call"] and arguments[-1] == "process":
    foreground = scenario.get("foreground", {}).get(option("-b"), "zsh")
    last_exit = {"code": 0} if option("-b") in scenario.get("exited", []) else None
    print(json.dumps({"child": {"name": "zsh"}, "foreground": {"name": foreground} if foreground else None, "last_exit": last_exit}))
elif arguments[:2] == ["block", "call"] and arguments[-1] == "program_status":
    block = option("-b")
    if block not in scenario["status"]:
        sys.stderr.write("block not found\n")
        sys.exit(1)
    stamp = scenario.get("stamps", {}).get(block, "")
    print(json.dumps({"records": [{"state": state, "app": "claude-code", "updated_at": stamp} for state in scenario["status"][block]]}))
else:
    sys.stderr.write("unexpected rex call: " + " ".join(arguments) + "\n")
    sys.exit(1)
'''

AREA_SESSION = {"session_id": "session:area", "label": "Billing"}


class OrchestrateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="ai-context-orchestrate-"))
        self.install = self.root / "install root"
        shutil.copytree(PAYLOAD, self.install / ".agents", ignore=shutil.ignore_patterns("__pycache__"))
        self.scripts = self.install / ".agents" / "skills" / "orchestrate" / "scripts"
        self.stub_bin = self.root / "stub-bin"
        self.stub_bin.mkdir()
        (self.stub_bin / "rex").write_text(REX_STUB)
        (self.stub_bin / "rex").chmod(0o755)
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
        self.assertEqual(track["note"], "green")

    def test_show_prints_one_line_per_track_for_every_area(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding", "--pr", "example/billing#4", "--note", "waiting on CI")
        self.run_script("board.py", "track", "Reports", "Spike - exports", "--title", "Export research")

        shown = self.run_script("board.py", "show")
        one_area = self.run_script("board.py", "show", "Billing")

        self.assertEqual(shown.stdout, "Billing\n  FIX-1 | Invoice rounding | example/billing#4 | waiting on CI\nReports\n  Spike - exports | Export research\n")
        self.assertEqual(one_area.stdout, "Billing\n  FIX-1 | Invoice rounding | example/billing#4 | waiting on CI\n")

    def test_an_area_is_found_whatever_its_case_or_spacing(self) -> None:
        self.run_script("board.py", "track", "billing", "FIX-1", "--title", "Invoice rounding")
        self.run_script("sessions.py", "open", str(self.repository), "Bug fix - invoice rounding", "--track", "FIX-1", "--", "claude")
        self.write_scenario({**json.loads(self.scenario.read_text()), "status": {"block:added": ["idle"]}})

        shown = self.run_script("board.py", "show", "BILLING ")
        status = self.run_script("sessions.py", "status", "Billing")

        self.assertEqual(shown.stdout, "billing\n  FIX-1 | Invoice rounding\n")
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

    def git(self, directory: pathlib.Path, *arguments: str) -> None:
        subprocess.run(["git", "-C", str(directory), "-c", "user.name=Test", "-c", "user.email=test@example.com", *arguments], check=True, capture_output=True)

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
