import json
import os
import pathlib
import signal
import subprocess
import sys
import time
from collections.abc import Callable

from support import TOOLS, ToolTest


class PaneTest(ToolTest):
    def rex(self, *labels: str, home: str = "", size: tuple[int, int] = (224, 78), tab: str = "") -> None:
        panes = [{"label": label, "block_id": f"old{at}"} for at, label in enumerate(labels)]
        layout = {"rect": [0, 0, 1, 1 / (len(panes) + 1)], "block_id": "mine"}

        for pane in panes:
            rect = [0, 0, 1, 1 / (len(panes) + 1)]
            layout = {"split": {"before": layout, "after": {"rect": rect, "block_id": pane["block_id"]}}}

        answers = {
            "block ls": {"blocks": panes},
            "session inspect": {
                "active_window_id": "tab",
                "windows": [{"window_id": "tab", "label": tab, "layers": [{"layout": layout}]}],
            },
            "block call": {"columns": size[0], "rows": size[1] // (len(panes) + 1)},
            "split": {"block_ids": ["new"]},
            "whoami": {"window_id": "tab", "session_id": "here"},
            "ls": {"sessions": [{"label": "start", "session_id": "here"}, {"label": home, "session_id": "home"}]},
            "new": {"session_id": "made"},
            "client ls": {"clients": [{"client_id": "mac", "info": {"kind": "app", "platform": "macos"}}]},
        }
        cases = "\n".join(f"'{words} '*) echo '{json.dumps(answer)}';;" for words, answer in answers.items())
        self.program("rex", f'echo "$*" >> {self.folder}/asked\ncase "$* " in\n{cases}\nesac')
        self.environment["REX_BLOCK"] = "mine"

    def asked(self) -> str:
        return (self.folder / "asked").read_text()

    def test_the_result_is_the_same_with_and_without_a_pane(self) -> None:
        command = ("run", "tests", "--", "sh", "-c", "echo out $MINE; echo err >&2; exit 3")
        self.environment["MINE"] = "kept"
        plain = self.tool("pane", *command)
        self.rex("run: tests")
        shown = self.tool("pane", *command)
        self.program("rex", "exit 1")
        broken = self.tool("pane", *command)
        self.program("rex", """echo '{"window_id": "tab", "windows": [], "blocks": []}'""")
        strange = self.tool("pane", *command)

        for done in (plain, shown, broken, strange):
            self.assertEqual((3, "out kept\nerr\n", ""), (done.returncode, done.stdout, done.stderr))

        self.assertIn("block ls -s mine -w tab --json\nblock close old0\n", self.asked())
        self.assertIn("block rename new failed: tests", self.asked())
        self.assertNotIn("close new", self.asked())

    def test_a_pane_closes_a_moment_after_the_command_passes(self) -> None:
        self.rex()
        self.program("sleep", f'echo "sleep $1" >> {self.folder}/asked')
        self.assertEqual(0, self.tool("pane", "run", "tests", "--", "true").returncode)
        self.assertTrue(self.becomes(lambda: "block close new" in self.asked()))
        self.assertIn("sleep 5\n", self.asked().partition("block close new")[0])
        self.assertIn("No such file", self.tool("pane", "run", "tests", "--", "missing").stderr)

    def test_a_pane_goes_where_its_lines_fit(self) -> None:
        for kind, labels, size, wanted in (
            ("run", (), (224, 78), "split -b mine --split=right"),
            ("run", (), (150, 78), "split -b mine --split=below"),
            ("follow", (), (400, 78), "split -b mine --split=below"),
            ("follow", ("follow: prod",), (224, 78), "split -b old0 --split=right"),
            ("follow", ("follow: prod",), (200, 78), "split -b old0 --split=below"),
            ("run", ("run: lint", "shell"), (150, 78), "split -b old0 --split=below"),
            ("follow", ("shell", "run: lint"), (224, 78), "split -b mine --split=below"),
            (
                "run",
                ("failed: lint",),
                (224, 78),
                "block close old0\nsession inspect mine --json\nsplit -b mine --split=right",
            ),
        ):
            with self.subTest(wanted, kind=kind):
                self.rex(*labels, size=size)
                self.tool("pane", kind, "new", "--", "true")
                self.assertIn(wanted, self.asked())
                (self.folder / "asked").unlink()

        self.rex(size=(80, 15))
        self.assertEqual("out\n", self.tool("pane", "run", "new", "--", "echo", "out").stdout)
        self.assertNotIn("split", self.asked())

    def test_output_shows_before_the_line_ends_and_stopping_reaches_every_process(self) -> None:
        script = "echo $$ > inner; printf dots; sleep 60; true"
        command = [sys.executable, "-B", str(TOOLS / "pane.py"), "run", "x", "--"]
        command += ["sh", "-c", f"sh -c '{script}'; true"]
        settings = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "start_new_session": True}

        for stop, number in ((os.kill, signal.SIGTERM), (os.killpg, signal.SIGKILL)):
            with self.subTest(stop.__name__):
                with subprocess.Popen(command, cwd=self.repo, env=self.environment, **settings) as process:
                    self.assertEqual(b"dots", os.read(process.stdout.fileno(), 9))
                    inner = int((self.repo / "inner").read_text())
                    stop(process.pid, number)

                gone = ["ps", "-p", str(inner)]
                self.assertTrue(
                    self.becomes(lambda gone=gone: subprocess.run(gone, capture_output=True, check=False).returncode)
                )

    def becomes(self, happened: Callable[[], object]) -> bool:
        for _ in range(50):
            if happened():
                return True

            time.sleep(0.1)

        return False

    def test_a_crash_gives_the_code_a_shell_gives(self) -> None:
        self.assertEqual(137, self.tool("pane", "run", "x", "--", "sh", "-c", "kill -9 $$").returncode)

    def test_a_tab_moves_to_the_session_of_its_repository(self) -> None:
        self.git("worktree", "add", "-q", str(self.folder / "other"), "main")

        for home, wanted in (
            ("Thing", "--to home"),
            ("", "new thing --json -- true\nwindow move tab -s here --to made"),
        ):
            with self.subTest(wanted):
                self.rex(home=home)
                self.assertEqual(0, self.tool("pane", "move", str(self.folder / "other"), "Fix it").returncode)
                self.assertIn("window rename tab Fix it", self.asked())
                self.assertIn(wanted, self.asked())

        self.assertIn("not in a Git repository", self.tool("pane", "move", str(self.home), "x").stderr)

    def settle(self, event: str, folder: pathlib.Path, tab: str = "Window 0d615774", chat: str = "") -> str:
        (self.folder / "asked").write_text("")
        self.rex(home="Thing", tab=tab)
        done = self.tool("settle", text=json.dumps({"hook_event_name": event, "cwd": str(folder), "session_id": chat}))
        self.assertEqual((0, ""), (done.returncode, done.stderr))

        return done.stdout + self.asked()

    def test_an_unnamed_tab_follows_its_chat_and_a_named_one_stays(self) -> None:
        (self.repo / "docs").mkdir()
        moved = self.settle("CwdChanged", self.repo / "docs")
        self.assertIn("window move tab -s here --to home\n", moved)
        self.assertNotIn("rename", moved)
        self.assertNotIn("move", self.settle("CwdChanged", self.home))
        self.assertNotIn("move", self.settle("CwdChanged", self.repo, tab="Orchestrator"))

        self.assertIn("has no title", self.settle("UserPromptSubmit", self.repo))
        self.assertNotIn("has no title", self.settle("UserPromptSubmit", self.repo, tab="Orchestrator"))

        self.program("rex", "exit 1")
        event = json.dumps({"hook_event_name": "CwdChanged", "cwd": str(self.repo)})
        self.assertEqual(("", ""), (self.tool("settle", text=event).stdout, self.tool("settle", text=event).stderr))

    def test_the_view_follows_only_the_tab_on_screen(self) -> None:
        select = "-C mac do session.select session_id=home window_id=tab"

        for shown, wanted in (("host/here", True), ("host/other", False), ("", False)):
            with self.subTest(shown):
                self.program("osascript", f"echo {shown}")
                self.assertEqual(wanted, select in self.settle("CwdChanged", self.repo))

    def test_a_new_chat_replaces_the_title_an_earlier_one_gave(self) -> None:
        self.program("osascript", "exit 1")
        self.rex(home="Thing")
        self.tool("pane", "move", str(self.repo), "Login timeout")

        for chat, tab, wanted in (
            ("one", "Login timeout", True),
            ("one", "Login timeout", False),
            ("two", "Login timeout", True),
            ("three", "By hand", False),
        ):
            with self.subTest(chat=chat, wanted=wanted):
                said = self.settle("UserPromptSubmit", self.repo, tab=tab, chat=chat)
                self.assertEqual(wanted, "from an earlier chat" in said)

    def test_a_title_says_what_the_chat_is_for(self) -> None:
        self.rex(home="Thing")

        for title in ("KEY-12 Login timeout", "key-12", "Make the login wait a bit longer"):
            self.assertIn("without a ticket number", self.tool("pane", "move", str(self.repo), title).stderr)
