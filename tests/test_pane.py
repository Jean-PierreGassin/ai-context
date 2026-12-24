import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable

from support import TOOLS, RexCase


class PaneTest(RexCase):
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
