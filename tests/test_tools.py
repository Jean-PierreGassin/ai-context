import json
import subprocess
import sys

from support import ToolTest


class RiskTest(ToolTest):
    def test_first_category_and_highest_trigger(self) -> None:
        rules = [
            "category docs L0 owner/* *.txt",
            "category all L1 owner/*",
            "trigger limits L3 path limits.toml -- tell the owner",
            r"trigger unsafe L2 line unsafe \{",
        ]
        self.write({"risk": "\n".join(rules)}, self.settings)

        for files, wanted in (
            ({"app.txt": "two\n"}, "L0: "),
            ({"run.rs": "safe\n"}, "L1: "),
            ({"run.rs": "unsafe {\n"}, "L2: "),
            ({"limits.toml": "\n"}, "L3: "),
        ):
            with self.subTest(wanted):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.commit(files)
                self.assertTrue(self.tool("risk").stdout.startswith(wanted))

        self.assertIn("follow-up: tell the owner", self.tool("risk").stdout)

    def test_without_settings_the_user_reads_the_diff(self) -> None:
        self.commit({"app.txt": "two\n"})

        self.assertTrue(self.tool("risk").stdout.startswith("L2: "))


class RecipeTest(ToolTest):
    def test_it_prints_the_recipe(self) -> None:
        missing = self.tool("recipe")
        self.assertEqual(1, missing.returncode)
        self.assertIn("owner-thing.md\n\nNo recipe yet.", missing.stdout)

        self.write({"verify/owner-thing.md": "Start: make run\n"}, self.settings)
        self.assertIn("Start: make run", self.tool("recipe").stdout)

        self.write({"verify/owner-thing.md": "- `Data files:` `totals/*`, `fees/*`\n"}, self.settings)
        self.commit({"totals/a.txt": "1\n"})
        self.write({"goal.md": "x", "run.txt": "x"}, self.folder)
        self.assertIn("Data changed: add old", self.tool("final_check", str(self.folder)).stdout)

        self.write({"verify/owner-thing.md": "step\n" * 61}, self.settings)
        self.assertEqual(1, self.tool("recipe").returncode)


class ProveTestsTest(ToolTest):
    def test_passing_without_the_change_proves_nothing(self) -> None:
        self.commit({"app.txt": "two\n", "tests/test_app.sh": "grep -q two app.txt\n", "tests/test_any.sh": "true\n"})

        self.assertIn("proven: the tests fail", self.tool("prove_tests", "sh", "tests/test_app.sh").stdout)
        self.assertIn("not proven", self.tool("prove_tests", "sh", "tests/test_any.sh").stdout)
        self.assertIn("fail with the change too", self.tool("prove_tests", "sh", "missing.sh").stdout)
        self.assertEqual("", self.git("status", "--porcelain"))

    def test_no_stale_python_cache_is_used(self) -> None:
        self.commit({"app.py": "A = 1\n"})
        self.git("push", "-q", "origin", "HEAD:main")
        self.commit({"app.py": "A = 2\n"})
        test = (sys.executable, "-c", "import app; assert app.A == 2")
        self.assertIn("proven: the tests fail", self.tool("prove_tests", *test).stdout)
        subprocess.run(test, cwd=self.repo, check=True)


class RemoveWorktreeTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("gh", "exit 1")
        self.tree = self.folder / "tree"
        self.git("worktree", "add", "-q", "-b", "side", str(self.tree), "main")

    def test_it_removes_only_saved_work(self) -> None:
        self.write({"new.txt": "x\n"}, self.tree)
        self.assertIn("uncommitted", self.tool("remove_worktree", str(self.tree)).stdout)

        self.git("add", "-A", at=self.tree)
        self.git("commit", "-qm", "x", at=self.tree)
        self.assertIn("on no remote", self.tool("remove_worktree", str(self.tree)).stdout)
        self.assertIn("main checkout", self.tool("remove_worktree", str(self.repo)).stdout)

        self.program("gh", f"echo {self.git('rev-parse', 'HEAD', at=self.tree)}")
        self.assertIn("removed", self.tool("remove_worktree", str(self.tree)).stdout)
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
        self.limits += '[counts]\n"*.txt" = 2\n[totals]\n"*.txt" = { lines = 5, bytes = 70 }\n'
        self.git("switch", "-q", "main")
        self.commit({"limits.toml": self.limits})
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "-C", "feature")

    def test_every_way_past_the_caps_is_caught(self) -> None:
        self.assertEqual("within limits\n", self.tool("bloat").stdout)

        for files, wanted in (
            ({"app.txt": "a\n" * 4}, "app.txt: 4 lines, the cap is 3"),
            ({"app.txt": "a; " * 20}, "app.txt: 60 bytes, the cap is 40"),
            ({"b.txt": "a\na\n", "c.txt": "a\n"}, "3 of *.txt, the cap is 2"),
            ({"app.txt": "a\na\na\n", "b.txt": "a\na\na\n"}, "total *.txt: 6 lines, the cap is 5"),
            ({"notes.md": "a\n"}, "notes.md: no cap"),
            ({"limits.toml": self.limits.replace("lines = 3", "lines = 9"), "app.txt": "a\n" * 4}, "app.txt: 4 lines"),
            ({"limits.toml": self.limits.replace("lines = 3", "lines = 9"), "app.txt": "b\n"}, "of its own"),
        ):
            with self.subTest(wanted):
                self.git("reset", "-q", "--hard", "main")
                self.commit(files)
                self.assertIn(wanted, self.tool("bloat").stdout)
