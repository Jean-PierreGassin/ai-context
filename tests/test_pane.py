import json
import os
import signal
import subprocess
import sys
import time

from support import TOOLS, ToolTest


class PaneTest(ToolTest):
    def rex(self, label: str = "", home: str = "") -> None:
        answers = {
            "block ls": {"blocks": [{"label": label, "block_id": "old"}]},
            "split": {"block_ids": ["new"]},
            "whoami": {"window_id": "tab", "session_id": "here"},
            "ls": {"sessions": [{"label": "start", "session_id": "here"}, {"label": home, "session_id": "home"}]},
            "new": {"session_id": "made"},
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
        self.rex(label="agent: tests")
        shown = self.tool("pane", *command)
        self.program("rex", "exit 1")
        broken = self.tool("pane", *command)

        for done in (plain, shown, broken):
            self.assertEqual((3, "out kept\nerr\n", ""), (done.returncode, done.stdout, done.stderr))

        self.assertIn("block ls -s mine -w tab --json\nblock close old\nsplit -b mine", self.asked())
        self.assertNotIn("close new", self.asked())

    def test_a_pane_closes_when_the_command_passes(self) -> None:
        self.rex()
        self.assertEqual(0, self.tool("pane", "run", "tests", "--", "true").returncode)
        self.assertIn("block close new", self.asked())
        self.assertIn("No such file", self.tool("pane", "run", "tests", "--", "missing").stderr)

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

                self.assertTrue(self.ends(inner))

    def ends(self, process: int) -> bool:
        for _ in range(50):
            if subprocess.run(["ps", "-p", str(process)], capture_output=True, check=False).returncode:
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
