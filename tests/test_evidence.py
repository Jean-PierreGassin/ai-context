from support import CheckCase


class EvidenceTest(CheckCase):
    def test_visible_work_needs_pictures(self) -> None:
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
        self.expect("tests/a.rs: <reason>\n    fn adds_two_numbers() {}\n")
        self.expect("AGENTS.md: <reason>\n    - Ask before a release.")
        self.write(
            {"goal.md": "Say two.\n\n- `tests/a.rs`: the sum is gone.\n- AGENTS.md: every release.\n"}, self.evidence
        )
        self.expect("final check: pass")

    def test_a_moved_line_is_not_lost_but_a_lost_copy_is(self) -> None:
        self.commit({"tests/a.rs": "fn adds() {}\nassert(total == 0)\nassert(total == 0)\n"})
        self.git("branch", "-f", "main")
        self.git("push", "-q", "origin", "main")
        self.change({"tests/a.rs": "fn other() {}\n", "tests/b.rs": "fn adds() {}\nassert(total == 0)\n"})
        self.expect("tests/a.rs: <reason>\n    assert(total == 0)\n")
        self.change({"tests/c.rs": "assert(total == 0)\n"})
        self.expect("final check: pass")
