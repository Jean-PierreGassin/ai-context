import json

from support import ToolTest


class FinalCheckTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.evidence = self.folder / "evidence"
        self.environment["REX_BLOCK"] = "mine"
        self.write({"goal.md": "Say two.\n"}, self.evidence)
        self.reviewer("pass")

    def answer(self, verdict: str, *problems: str, changes_data: bool = False) -> dict:
        return {"changes_data": changes_data, "verdict": verdict, "seen": [], "problems": problems, "unsure": []}

    def reviewer(self, verdict: str, *problems: str, changes_data: bool = False) -> None:
        result = json.dumps({"structured_output": self.answer(verdict, *problems, changes_data=changes_data)})
        self.program("claude", f"(cat; echo pane: $REX_BLOCK) > {self.folder}/asked.txt\necho '{result}'")

    def check(self, *arguments: str) -> tuple[int, str]:
        done = self.tool("final_check", str(self.evidence), *arguments)
        self.assertEqual("", done.stderr)

        return done.returncode, done.stdout

    def expect(self, wanted: str, *arguments: str) -> None:
        self.assertIn(wanted, self.check(*arguments)[1])

    def change(self, files: dict[str, str]) -> None:
        self.commit(files)
        (self.evidence / "run.txt").unlink(missing_ok=True)
        self.record("cat", "app.txt")

    def record(self, *command: str) -> str:
        done = self.tool("record", str(self.evidence), "--", *command)

        return done.stdout + done.stderr

    def test_a_pass_belongs_to_one_commit(self) -> None:
        self.change({"app.txt": "two\n"})
        self.assertEqual((0, "final check: pass\n"), self.check())
        self.prints("final check passed", "risk")

        self.commit({"app.txt": "three\n"})
        self.prints("final check missing", "risk")
        self.expect("run.txt is older than the commit")

    def test_untidy_work_is_not_judged(self) -> None:
        self.change({"app.txt": "two\n"})
        self.write({"app.txt": "three\n"})
        self.expect("Commit everything first")

        self.change({"a.ts": "const a = 1; // b\n"})
        self.expect("a.ts:1 comment")

    def test_visible_changes_need_pictures(self) -> None:
        self.change({"page.css": "p { color: red }\n"})
        self.expect("add result.png and the agreed target.png")

        self.write({"result.png": "x"}, self.evidence)
        self.expect("Add the agreed target as")

        self.write({"target.md": "A red paragraph.\n"}, self.evidence)
        self.expect("final check: pass")

    def test_data_changes_need_approval(self) -> None:
        self.write({"verify/owner-thing.md": "Data files: totals/*\n"}, self.settings)
        self.change({"totals/sum.py": "print(2)\n"})
        self.expect("Data changed: add old")

        self.write({"old/out.txt": "a 1\nb 1\n", "new/out.txt": "a 1\nb 2\n", "input.txt": "x.csv\n"}, self.evidence)
        self.expect("Not in approved.txt: out.txt: +b 2")

        self.write({"approved.txt": "out.txt: -b 1\nout.txt: +b 2\n"}, self.evidence)
        self.expect("final check: pass")

    def test_a_changed_calculation_needs_a_comparison(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer("pass", changes_data=True)
        self.expect("It changes data or a calculation: add old/, new/")
        self.write({"old/out.txt": "1\n", "new/out.txt": "1\n", "input.txt": "x.csv\n"}, self.evidence)
        self.expect("final check: pass")
        self.assertIn('"changes_data": true', max((self.state / "final-check").iterdir()).read_text())

    def test_three_failed_rounds_stop(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer("pass", "It prints one.")

        first = "final check: fail\n- It prints one.\n"
        again = "change the approach, do not patch it again:\n"
        self.assertEqual((1, first), self.check())

        for earlier in (1, 2):
            code, said = self.check()
            self.assertEqual((1, first), (code, said[: len(first)]))
            self.assertTrue(said.endswith(again + "- earlier: It prints one.\n" * earlier))

        self.expect("final check: stopped")
        self.reviewer("pass")
        self.expect("final check: pass", "--after-person")

    def test_the_reviewer_sees_what_was_waved_through(self) -> None:
        self.write({"verify/owner-thing.md": "Run it.\nCompare the totals.\n"}, self.settings)
        self.change({"app.txt": "two\n"})
        self.check()
        self.write({"verify/owner-thing.md": "Run it.\n"}, self.settings)
        self.write({"agents-kept": "abc12345 The name comes from the API.\n"}, self.repo / ".git")
        self.check()
        asked = (self.folder / "asked.txt").read_text()

        self.assertTrue(asked.endswith("pane:\n"))
        self.assertIn("removed since the last passed check:\nCompare the totals.", asked)
        self.assertIn("abc12345 The name comes from the API.", asked)

    def test_no_answer_is_not_a_pass(self) -> None:
        self.change({"app.txt": "two\n"})
        self.program("claude", "exit 1")
        self.assertIn("no answer", self.tool("final_check", str(self.evidence)).stderr)
        self.prints("final check missing", "risk")

    def test_codex_is_asked_next(self) -> None:
        self.change({"app.txt": "two\n"})
        self.program("claude", "echo 'Not logged in'; exit 1")
        answer = json.dumps(self.answer("pass"))
        find_output = 'while [ "$1" != --output-last-message ]; do shift; done'
        self.program("codex", f"{find_output}\necho '{answer}' > \"$2\"")

        self.expect("final check: pass")

    def test_only_the_recorder_writes_the_run(self) -> None:
        self.change({"app.txt": "two\n"})
        self.assertIn("no such program", self.record("missing-program"))
        self.assertEqual("out\nerr\n", self.record("sh", "-c", "echo out; echo err >&2; exit 3"))
        run = self.evidence / "run.txt"
        self.assertIn("out\nerr\n\nexit 3\n", run.read_text())
        self.expect("final check: pass")

        run.write_text(run.read_text().replace("exit 3", "exit 0"))
        self.expect("was not written by record.py alone")
        self.assertIn("changed by hand", self.record("true"))

        run.unlink()
        self.write({"app.txt": "three\n"})
        self.record("git", "log", "-1")
        self.git("restore", ".")
        self.expect("older than the commit")

    def test_a_lost_test_or_rule_needs_a_reason(self) -> None:
        files = {
            "tests/a.rs": "fn adds_two_numbers() {}\nfn keeps_order() {}\n",
            "AGENTS.md": "- Ask before a release.\n",
        }
        self.commit(files)
        self.git("branch", "-f", "main")
        self.git("push", "-q", "origin", "main")
        self.change({"tests/a.rs": "fn keeps_the_order() {}\n", "AGENTS.md": "- Ask before every release.\n"})
        self.expect("tests/a.rs lost or changed 2 lines, such as: fn adds_two_numbers() {}")
        self.expect("AGENTS.md lost or changed 1 lines")
        self.write(
            {"goal.md": "Say two.\n\n- `tests/a.rs`: the sum is gone.\n- AGENTS.md: every release.\n"}, self.evidence
        )
        self.expect("final check: pass")

    def test_a_moved_line_is_not_lost_but_a_lost_copy_is(self) -> None:
        self.commit({"tests/a.rs": "fn adds() {}\nassert(total == 0)\nassert(total == 0)\n"})
        self.git("branch", "-f", "main")
        self.git("push", "-q", "origin", "main")
        self.change({"tests/a.rs": "fn other() {}\n", "tests/b.rs": "fn adds() {}\nassert(total == 0)\n"})
        self.expect("tests/a.rs lost or changed 1 lines, such as: assert(total == 0)")
        self.change({"tests/c.rs": "assert(total == 0)\n"})
        self.expect("final check: pass")
