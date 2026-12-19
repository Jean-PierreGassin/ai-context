import json
import subprocess
import sys
import tomllib
from unittest import mock

import risk
from support import TOOLS, ToolTest


class RiskTest(ToolTest):
    def test_first_category_and_highest_trigger(self) -> None:
        rules = [
            "category careful L3 owner/* AGENTS.md",
            "category docs L0 owner/* *.txt",
            "category all L1 owner/*",
            "trigger limits L3 path limits.toml -- tell the owner",
            r"trigger unsafe L2 line unsafe \{",
        ]
        self.write({"risk": "\n".join(rules)}, self.settings)

        for files, wanted in (
            ({"app.txt": "two\n"}, "L0 (summary only): "),
            ({"run.rs": "safe\n"}, "L1 (you check the result): "),
            ({"app.txt": "two\n", "run.rs": "safe\n"}, "L1 (you check the result): "),
            ({"AGENTS.md": "two\n", "app.txt": "two\n"}, "L3 (you decide): "),
            ({"run.rs": "unsafe {\n"}, "L2 (you read the diff): "),
            ({"run.rs": "unsafe {\n"}, "L2 (you read the diff): a changed line set off the `unsafe` rule (L2)"),
            ({"app.txt": "two\n", "run.rs": "safe\n"}, "L1 (you check the result): the `all` rule (L1) covers run.rs"),
            ({"limits.toml": "\n"}, "L3 (you decide): limits.toml set off the `limits` rule (L3)"),
        ):
            with self.subTest(wanted):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.commit(files)
                self.assertTrue(self.tool("risk").stdout.startswith(wanted))

        self.prints("follow-up: tell the owner", "risk")

    def test_shipped_rules_follow_the_machine_and_name_no_repository(self) -> None:
        shipped = tomllib.loads((TOOLS / "risk.toml").read_text())["rules"]

        with mock.patch.object(risk, "setting", return_value=["category mine L0 owner/*"]):
            self.assertEqual(risk.rules(), ["category mine L0 owner/*", *shipped])

        self.assertEqual([rule for rule in shipped if rule.split()[0] == "category" and rule.split()[3] != "*"], [])

    def test_without_settings_the_user_reads_the_diff(self) -> None:
        self.commit({"app.txt": "two\n"})
        self.prints("L2 (you read the diff): no risk rule covers app.txt, so it defaults to L2\n", "risk")


class RecipeTest(ToolTest):
    def test_it_prints_the_recipe(self) -> None:
        missing = self.tool("recipe")
        self.assertEqual(1, missing.returncode)
        self.assertIn("owner-thing.md\n\nNo recipe yet.", missing.stdout)

        self.write({"verify/owner-thing.md": "Start: make run\n"}, self.settings)
        self.prints("Start: make run", "recipe")

        self.write({"verify/owner-thing.md": "- `Data files:` `totals/*`, `fees/*`\n"}, self.settings)
        self.commit({"totals/a.txt": "1\n"})
        self.write({"goal.md": "x", "run.txt": "x"}, self.folder)
        self.prints("Data changed: add old", "final_check", str(self.folder))

        self.write({"verify/owner-thing.md": "step\n" * 61}, self.settings)
        self.assertEqual(1, self.tool("recipe").returncode)


class ProveTestsTest(ToolTest):
    def test_passing_without_the_change_proves_nothing(self) -> None:
        self.commit({"app.txt": "two\n", "tests/test_app.sh": "grep -q two app.txt\n", "tests/test_any.sh": "true\n"})

        self.prints("proven: the tests fail", "prove_tests", "sh", "tests/test_app.sh")
        self.prints("not proven", "prove_tests", "sh", "tests/test_any.sh")
        self.prints("fail with the change too", "prove_tests", "sh", "missing.sh")
        self.assertEqual("", self.git("status", "--porcelain"))

    def test_no_stale_python_cache_is_used(self) -> None:
        self.commit({"app.py": "A = 1\n"})
        self.git("push", "-q", "origin", "HEAD:main")
        self.commit({"app.py": "A = 2\n"})
        test = (sys.executable, "-c", "import app; assert app.A == 2")
        self.prints("proven: the tests fail", "prove_tests", *test)
        subprocess.run(test, cwd=self.repo, check=True)


class RemoveWorktreeTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("gh", "exit 1")
        self.tree = self.folder / "tree"
        self.git("worktree", "add", "-q", "-b", "side", str(self.tree), "main")

    def test_it_removes_only_saved_work(self) -> None:
        self.write({"new.txt": "x\n"}, self.tree)
        self.prints("uncommitted", "remove_worktree", str(self.tree))

        self.git("add", "-A", at=self.tree)
        self.git("commit", "-qm", "x", at=self.tree)
        self.prints("on no remote", "remove_worktree", str(self.tree))
        self.prints("main checkout", "remove_worktree", str(self.repo))

        self.program("gh", f"echo {self.git('rev-parse', 'HEAD', at=self.tree)}")
        self.prints("removed", "remove_worktree", str(self.tree))
        self.assertFalse(self.tree.exists())
        self.assertEqual("", self.git("branch", "--list", "side"))


class WatchPrTest(ToolTest):
    def answer(self, comments: list[dict], **changes: object) -> None:
        view = {"author": {"login": "me"}, "state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": "a" * 40}
        view |= {"statusCheckRollup": [{"name": "lint", "conclusion": "SUCCESS"}], **changes}
        self.write({"view.json": json.dumps(view), "comments.json": json.dumps(comments)}, self.folder)
        cases = f"issues/*) cat {self.folder}/comments.json;; repos/*) echo '[]';; *) cat {self.folder}/view.json;;"
        self.program("gh", f'case "$2" in repos/owner/thing/{cases} esac')

    def watch(self) -> subprocess.CompletedProcess[str]:
        return self.tool("watch_pr", "owner/thing", "3")

    def test_each_event_is_told_once(self) -> None:
        comment = {"user": {"login": "bot"}, "html_url": "link", "updated_at": "now", "body": "Look"}
        self.answer([comment, comment | {"user": {"login": "me"}}])
        self.assertEqual("feedback from bot: link now\ngreen on aaaaaaa\n", self.watch().stdout)

        failed = {"name": "unit", "conclusion": "FAILURE", "detailsUrl": "log"}
        self.answer([comment], statusCheckRollup=[failed], mergeable="CONFLICTING")
        self.assertEqual("check failed on aaaaaaa: unit log\nconflict on aaaaaaa\n", self.watch().stdout)

        self.answer([comment], state="MERGED")
        self.assertEqual("merged\n", self.watch().stdout)

    def test_without_access_it_says_so(self) -> None:
        self.program("gh", "echo 'not logged in' >&2; exit 4")
        self.assertIn("not logged in", self.watch().stderr)


class BloatTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.limits = '[files]\n"*.txt" = { lines = 3, bytes = 40 }\n"limits.toml" = { lines = 9, bytes = 900 }\n'
        self.limits += '"*.json" = { lines = 9, bytes = 900 }\n[counts]\nhooks = 1\n'
        self.git("switch", "-q", "main")
        self.commit({"limits.toml": self.limits})
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "-C", "feature")

    def test_every_way_past_the_caps_is_caught(self) -> None:
        self.assertEqual("within limits\n", self.tool("bloat").stdout)
        wider = {"limits.toml": self.limits.replace("lines = 3", "lines = 9")}

        for files, wanted in (
            ({"app.txt": "a\n" * 4}, "app.txt: 4 lines, the cap is 3"),
            ({"app.txt": "a; " * 20}, "app.txt: 60 bytes, the cap is 40"),
            ({f"{number}.txt": "a\na\na\n" for number in range(20)}, "within limits"),
            ({"home/codex/hooks.json": '{"hooks": {"Stop": [{"hooks": [{}, {}]}]}}'}, "2 hooks, the cap is 1"),
            ({"notes.md": "a\n"}, "notes.md: no cap"),
            (wider | {"app.txt": "a\n" * 4}, "app.txt: 4 lines"),
            (wider | {"app.txt": "b\n"}, "of its own"),
        ):
            with self.subTest(wanted):
                self.git("reset", "-q", "--hard", "main")
                self.commit(files)
                self.prints(wanted, "bloat")
