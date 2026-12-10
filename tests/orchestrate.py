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
            (gated.returncode, gated.stdout),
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

    def test_the_gate_reads_an_unmatched_change_as_needing_the_diff_read(self) -> None:
        self.gate_rules("# levels\ncategory invoices L0 example/billing app/Invoices/*\ncategory reports L0 example/reports\nteardown /work/* echo it's gone\n")
        checkout = self.gated_change({"README.md": "notes\n"})

        gated = self.run_script("gate.py", str(checkout))

        self.assertEqual(gated.stdout, "level L2: the user reads the diff\ncategory none matched, so L2\n")

    def test_the_gate_diffs_against_the_base_it_is_given(self) -> None:
        self.gate_rules("trigger migrations L3 path database/migrations/*\n")
        checkout = self.gated_change({"database/migrations/add_total.php": "up\n"})
        self.git(checkout, "commit", "-q", "--allow-empty", "-m", "after")

        gated = self.run_script("gate.py", str(checkout), "--base", "HEAD~1")

        self.assertEqual(gated.stdout, "level L2: the user reads the diff\ncategory none matched, so L2\n")

    def test_the_gate_refuses_rules_it_cannot_read_and_a_folder_it_cannot_diff(self) -> None:
        self.gate_rules("category invoices L7 example/billing\ntrigger money L2 line (\ntrigger secrets L3 path .env extra\ntrgger money L3 line fee\n")
        checkout = self.gated_change({"README.md": "notes\n"})
        bad_rules = self.run_script("gate.py", str(checkout))
        self.gate_rules("")
        no_trunk = self.run_script("gate.py", str(self.repository))

        self.assertEqual(bad_rules.returncode, 1)
        self.assertEqual([line.split(":")[0] for line in bad_rules.stderr.splitlines()[1:]], ["line 1", "line 2", "line 3", "line 4"])
        self.assertEqual((no_trunk.returncode, no_trunk.stderr), (1, "gate: could not diff " + str(self.repository) + " against a trunk branch\n"))

    def test_boards_stay_in_the_state_folder(self) -> None:
        self.run_script("board.py", "track", "Billing", "FIX-1", "--title", "Invoice rounding")
        self.open_tabs()

        self.assertTrue(self.board_path().is_file())
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.install.rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
