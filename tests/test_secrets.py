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
            "API_TOKENS=sunshine,rainbow",
            "EMPTY_KEY= # none",
        ]
        self.write({"shop.env": "\n".join(lines)})
        script = """
import base64, json, os, sys, time, urllib.parse
key = os.environ["API_KEY"]
print(os.environ["APP_NAME"], os.environ["AUTH_DRIVER"], len(key), os.environ["LATER"], [os.environ["EMPTY_KEY"]])
print(key, urllib.parse.quote(key, safe=""), json.dumps(os.environ["DB_PASSWORD"]), os.environ["DATABASE_URL"])
print(base64.b64encode(key.encode()).decode(), base64.b64encode(f"user:{key}".encode()).decode())
print(key.encode().hex(), key.replace("/", chr(92) + "/"), os.environ["PLACE"] == os.environ["HOME"] + "/x1y2")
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
        visible = "APP_NAME, AUTH_DRIVER, DB_USER, MAIL_PASSWORD, mail_pwd, AUTH_HOST, LATER, CACHE_URL (a part of it), API_TOKENS (a part of it)"
        self.assertEqual(f"Visible in the output, because the value is plain: {visible}\n", done.stderr)

    def test_only_plain_values_stay_visible(self) -> None:
        for value, piece, is_visible in (
            ("Demo Shop", "Demo Shop", True),
            ("eu-west-1", "eu-west-1", True),
            ("v1.2.3", "v1.2.3", True),
            ("redis://localhost:6379", "redis://localhost:6379", True),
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

    def test_a_value_is_read_as_a_shell_reads_it(self) -> None:
        for line, wanted in (
            ('A="abc"#note', "abc"),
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

        for line in ('A="abc', "A='abc'def"):
            self.write({"a.env": line})
            self.assertIn("A has text", self.tool("pane", "run", "--secrets", "a.env", "x", "--", "true").stderr)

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
