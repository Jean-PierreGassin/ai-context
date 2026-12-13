import json
import os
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
        command = [
            sys.executable,
            "-B",
            str(TOOLS / "pane.py"),
            "run",
            "x",
            "--",
            "sh",
            "-c",
            f"sh -c '{script}'; true",
        ]
        process = subprocess.Popen(
            command, cwd=self.repo, env=self.environment, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )

        with process:
            self.assertEqual(b"dots", os.read(process.stdout.fileno(), 9))
            inner = int((self.repo / "inner").read_text())
            process.terminate()
            self.assertEqual(1, process.wait())

        for _ in range(50):
            if subprocess.run(["ps", "-p", str(inner)], capture_output=True, check=False).returncode:
                return

            time.sleep(0.1)

        self.fail("the inner process still runs")

    def test_secrets_reach_the_program_and_not_the_output(self) -> None:
        key = "sk_test_abcDEF123+/="
        lines = [
            "APP_NAME=Demo Shop",
            "AUTH_DRIVER=local",
            f'export API_KEY="{key}" # ours',
            "DB_PASSWORD='p@ss word!'",
        ]
        lines += [
            "DB_USER=shop",
            "DATABASE_URL=postgres://${DB_USER}:hunter2secret@localhost/shop",
            "PLACE=${HOME}/x",
            "MAIL_PASSWORD=sunshine",
            "mail_pwd=sunshine",
            "CACHE_URL=redis://u:secret@localhost/1",
            "AUTH_HOST=localhost",
            "LATER=a#b # ours",
            "EMPTY_KEY= # none",
        ]
        self.write({"shop.env": "\n".join(lines)})
        script = """
import base64, json, os, sys, time, urllib.parse
key = os.environ["API_KEY"]
print(os.environ["APP_NAME"], os.environ["AUTH_DRIVER"], len(key), os.environ["LATER"], [os.environ["EMPTY_KEY"]])
print(key, urllib.parse.quote(key, safe=""), json.dumps(os.environ["DB_PASSWORD"]), os.environ["DATABASE_URL"])
print(base64.b64encode(key.encode()).decode(), base64.b64encode(f"user:{key}".encode()).decode())
print(key.encode().hex(), key.replace("/", chr(92) + "/"), os.environ["PLACE"] == os.environ["HOME"] + "/x")
for whole in (key, base64.b64encode(f"user:{key}".encode()).decode()):
    sys.stdout.write(whole[:13])
    sys.stdout.flush()
    time.sleep(0.2)
    print(whole[13:])
"""
        done = self.tool("pane", "run", "--secrets", "shop.env", "x", "--", sys.executable, "-c", script)
        wanted = [
            "Demo Shop local 20 a#b ['']",
            '<K> <K> "<P>" <U>',
            "<K> <K>",
            "<K> <K> True",
            "<K>",
            "<K>",
            "",
        ]
        shown = done.stdout.replace("<API_KEY hidden>=", "<K>").replace("<API_KEY hidden>", "<K>")
        shown = shown.replace("<DB_PASSWORD hidden>", "<P>").replace("<DATABASE_URL hidden>", "<U>")
        self.assertEqual(wanted, shown.split("\n"))
        visible = "APP_NAME, AUTH_DRIVER, DB_USER, MAIL_PASSWORD, mail_pwd, AUTH_HOST, LATER, CACHE_URL (a part of it)"
        self.assertEqual(f"Visible in the output, because the value is plain: {visible}\n", done.stderr)

    def test_only_plain_values_stay_visible(self) -> None:
        for value, piece, is_visible in (
            ("Demo Shop", "Demo Shop", True),
            ("eu-west-1", "eu-west-1", True),
            ("https://api.example.com", "https://api.example.com", True),
            ("eyJhbGci.eyJzdWIi.abc123", "eyJhbGci.eyJzdWIi.abc123", False),
            ("https://hooks.example.com/services/T0/abc123", "abc123", False),
            ("postgres://db/shop?user=u&password=hunter2x", "hunter2x", False),
            ("https://tokenABC99@host/x", "tokenABC99", False),
            ("AccountName=a;AccountKey=abcDEF123+/==;End=z", "abcDEF123+/==", False),
            ("postgres://u:hunter2@secret9@h/d", "hunter2@secret9", False),
            ("postgres://u:p%40ssWord9@h/d", "p@ssWord9", False),
            ("postgres://u:correct-horse@h/d", "correct-horse", False),
            ('{"user":"u","password":"hunter2x"}', "hunter2x", False),
            ('{"password": "correct-horse"}', "correct-horse", False),
            ("[one|hunter2x](abc123)", "hunter2x", False),
            (r'{"a":{"key":"abcDEF12\/3ghi"}}', "abcDEF12/3ghi", False),
            (r'{"password":"hunter\u00269secret"}', "hunter&9secret", False),
            (r'{"password":"p\"correct-horse"}', 'p"correct-horse', False),
            ('["sunshine","correct-horse"]', "correct-horse", False),
            ("user:correct-horse@tcp(localhost:3306)/shop", "correct-horse", False),
        ):
            with self.subTest(value):
                self.write({"a.env": f"A='{value}'"})
                done = self.tool("pane", "run", "--secrets", "a.env", "x", "--", "printf", "%s\\n", value, piece)
                self.assertEqual(
                    "" if is_visible else "<A hidden>\n<A hidden>\n", done.stdout.replace(f"{value}\n", "")
                )
                self.assertEqual(is_visible, "plain: A\n" in done.stderr)

    def test_production_secrets_need_the_user(self) -> None:
        self.write(
            {"a.env": "API_KEY=sk_live_abcdef", "b.env": "APP_ENV=production", "prod.env": "A=1", "c.env": "A=1"}
        )

        for name, wanted in (("a", 1), ("b", 1), ("prod", 1), ("c", 0)):
            with self.subTest(name):
                done = self.tool("pane", "run", "--secrets", f"{name}.env", "x", "--", "true")
                self.assertEqual(wanted, done.returncode)

        done = self.tool("pane", "run", "--secrets", "b.env", "--production", "x", "--", "true")
        self.assertEqual(0, done.returncode)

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
