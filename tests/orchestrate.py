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
    print(json.dumps({"records": [{"state": state, "app": "claude-code"} for state in scenario["status"][block]]}))
else:
    sys.stderr.write("unexpected rex call: " + " ".join(arguments) + "\n")
    sys.exit(1)
'''

SOURCE_STUB = r'''#!/usr/bin/env python3
import json
import os
import pathlib
import sys

scenario = json.loads(pathlib.Path(os.environ["REX_STUB_SCENARIO"]).read_text())
tool = pathlib.Path(sys.argv[0]).name
with open(os.environ["REX_STUB_CALLS"], "a") as handle:
    handle.write(tool + " " + " ".join(sys.argv[1:]) + "\n")
answer = scenario.get(tool)
if answer is None:
    sys.stderr.write(tool + " failed\n")
    sys.exit(1)
print(json.dumps(answer))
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

        for tool in ("acli", "gh"):
            (self.stub_bin / tool).write_text(SOURCE_STUB)
            (self.stub_bin / tool).chmod(0o755)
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

    def intake_sources(self, jira: object, github: object) -> None:
        (self.config / "agents" / "orchestrate").write_text(
            "teardown /work/* echo it's gone\n"
            'intake jira https://tracker.example/browse "assignee = currentUser()"\nintake github "review-requested:@me is:open"\n'
        )
        scenario = json.loads(self.scenario.read_text())
        scenario.update(acli=jira, gh=github)
        self.write_scenario(scenario)

    def test_intake_prints_each_new_or_changed_item_once(self) -> None:
        issue = {"key": "FIX-1", "fields": {"summary": "Invoice rounding", "status": {"name": "To Do"}}}
        review = {"html_url": "https://github.example/example/billing/pull/4", "title": "Round invoices", "updated_at": "2026-12-01T00:00:00Z"}
        self.intake_sources([issue], {"items": [review]})

        first = self.run_script("intake.py")
        again = self.run_script("intake.py")
        self.intake_sources([{**issue, "fields": {**issue["fields"], "status": {"name": "In Progress"}}}], {"items": [{**review, "updated_at": "2026-12-02T00:00:00Z"}]})
        moved = self.run_script("intake.py")

        self.assertEqual(
            (first.returncode, first.stdout),
            (0, "jira | FIX-1 To Do | Invoice rounding | https://tracker.example/browse/FIX-1\ngithub | Round invoices | https://github.example/example/billing/pull/4\n"),
            first.stderr,
        )
        self.assertEqual((again.returncode, again.stdout), (0, ""))
        self.assertEqual(
            moved.stdout,
            "jira | FIX-1 In Progress | Invoice rounding | https://tracker.example/browse/FIX-1\ngithub | Round invoices | https://github.example/example/billing/pull/4\n",
        )
        self.assertIn("acli jira workitem search --jql assignee = currentUser() --fields key,summary,status --paginate --json\n", self.calls.read_text())
        self.assertIn("gh api -X GET search/issues -f q=review-requested:@me is:open -f sort=updated -f order=desc -f per_page=100\n", self.calls.read_text())

    def test_intake_reports_a_source_it_could_not_read_and_keeps_the_rest(self) -> None:
        review = {"html_url": "https://github.example/example/billing/pull/4", "title": "Round invoices", "updated_at": "2026-12-01T00:00:00Z"}
        self.intake_sources(None, {"items": [review]})

        read = self.run_script("intake.py")
        (self.config / "agents" / "orchestrate").write_text('intake github "is:open\nintake github\nintake gitlab is:open\n')
        malformed = self.run_script("intake.py")
        (self.config / "agents" / "orchestrate").write_text("")
        unconfigured = self.run_script("intake.py")

        self.assertEqual(
            (read.returncode, read.stdout, read.stderr),
            (1, "github | Round invoices | https://github.example/example/billing/pull/4\n", 'intake: could not read jira https://tracker.example/browse assignee = currentUser()\n'),
        )
        self.assertEqual([line.split(":")[1] for line in malformed.stderr.splitlines()], [" line 1", " line 2", " line 3"])
        self.assertEqual((malformed.returncode, unconfigured.returncode), (1, 1))

    def test_boards_stay_in_the_state_folder(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding")
        self.open_tabs()

        self.assertTrue(self.board_path().is_file())
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.install.rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
