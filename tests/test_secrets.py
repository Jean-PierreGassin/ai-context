import sys

from support import ToolTest


class SecretsTest(ToolTest):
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
            "PLACE=${HOME}/x1y2",
            "MAIL_PASSWORD=sunshine",
            "mail_pwd=sunshine",
            "CACHE_URL=redis://u:secret@localhost/1",
            "AUTH_HOST=localhost",
            "LATER=a#b # ours",
            "EMPTY_KEY= # none",
        ]
        self.write({"shop.env": "\n".join(lines)})
        script = """
import json, os, sys, time, urllib.parse
key = os.environ["API_KEY"]
print(os.environ["APP_NAME"], os.environ["AUTH_DRIVER"], len(key), os.environ["LATER"], [os.environ["EMPTY_KEY"]])
print(key, urllib.parse.quote(key, safe=""), json.dumps(os.environ["DB_PASSWORD"]), os.environ["DATABASE_URL"])
print(os.environ["PLACE"] == os.environ["HOME"] + "/x1y2")
sys.stdout.write(key[:13])
sys.stdout.flush()
time.sleep(0.2)
print(key[13:])
print(key, file=sys.stderr)
"""
        done = self.tool("pane", "run", "--secrets", "shop.env", "x", "--", sys.executable, "-c", script)
        wanted = [
            "Demo Shop local 20 a#b ['']",
            '<API_KEY hidden> <API_KEY hidden> "<DB_PASSWORD hidden>" <DATABASE_URL hidden>',
            "True",
            "<API_KEY hidden>",
            "<API_KEY hidden>",
            "",
        ]
        self.assertEqual(wanted, done.stdout.split("\n"))
        visible = "APP_NAME, AUTH_DRIVER, DB_USER, MAIL_PASSWORD, mail_pwd, CACHE_URL, AUTH_HOST, LATER"
        self.assertEqual(f"Not hidden, because the value or its password is plain: {visible}\n", done.stderr)

    def test_only_plain_values_stay_visible(self) -> None:
        for value, piece, is_visible in (
            ("Demo Shop", "Demo Shop", True),
            ("eu-west-1", "eu-west-1", True),
            ("v1.2.3", "v1.2.3", True),
            ("redis://localhost:6379", "redis://localhost:6379", True),
            ("https://api.example.com", "https://api.example.com", True),
            ("eyJhbGci.eyJzdWIi.abc123", "eyJhbGci.eyJzdWIi.abc123", False),
            ("postgres://u:hunter2@secret9@h/d", "hunter2@secret9", False),
            ("postgres://u:p%40ssWord9@h/d", "p@ssWord9", False),
            ("postgres://u:correct-horse@h/d", "correct-horse", False),
            ("p@ss word!/1", "p%40ss%20word!%2F1", False),
            ("p@ss word!/1", "p%40ss%20word%21/1", False),
            ("p@ss word!/1", r"p@ss word!\/1", False),
            ('pässw"ord1', r"pässw\"ord1", False),
            ('pässw"ord1', r"p\u00e4ssw\"ord1", False),
            ("first line 1x\nsecond line 2y", "second line 2y", False),
        ):
            with self.subTest(value):
                self.write({"a.env": f"A='{value}'"})
                done = self.tool("pane", "run", "--secrets", "a.env", "x", "--", "printf", "%s\\n", value, piece)
                self.assertEqual(
                    "" if is_visible else "<A hidden>\n<A hidden>\n", done.stdout.replace(f"{value}\n", "")
                )
                self.assertEqual(is_visible, "plain: A\n" in done.stderr)

    def test_a_short_line_of_a_value_is_not_hidden_elsewhere(self) -> None:
        self.write({"a.env": 'A=\'{\n  "key": "abcDEF12"\n}\''})
        done = self.tool(
            "pane", "run", "--secrets", "a.env", "x", "--", "printf", "%s\\n", "{ }", '  "key": "abcDEF12"'
        )
        self.assertEqual("{ }\n<A hidden>\n", done.stdout)

    def test_a_value_is_read_or_refused(self) -> None:
        for line, wanted in (
            ('export A="abc"; # note', "abc"),
            ("A='a b' # note", "a b"),
            ("A=a#b # note", "a#b"),
            ('A="two\nlines"', "two\nlines"),
            ("A=", ""),
        ):
            with self.subTest(line):
                self.write({"a.env": line})
                done = self.tool("pane", "run", "--secrets", "a.env", "x", "--", "sh", "-c", 'printf %s "$A" | wc -c')
                self.assertEqual(len(wanted), int(done.stdout))

        for line in ('A="abc', "A='abc'def", 'A="abc"#note', 'A="abc\\\nd"'):
            self.write({"a.env": line})
            self.assertIn("A is quoted", self.tool("pane", "run", "--secrets", "a.env", "x", "--", "true").stderr)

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
