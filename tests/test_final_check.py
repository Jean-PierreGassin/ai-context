import json

from support import CheckCase


class FinalCheckTest(CheckCase):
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

    def test_a_changed_calculation_needs_a_comparison(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(changes_data=True)
        self.expect("It changes data or a calculation: add old/, new/")
        self.write({"old/out.txt": "1\n", "new/out.txt": "1\n", "input.txt": "x.csv\n"}, self.evidence)
        self.expect("final check: pass")
        self.assertIn('"changes_data": true', max((self.state / "final-check").iterdir()).read_text())

    def test_only_a_confirmed_problem_fails(self) -> None:
        self.change({"app.txt": "two\n"})
        small = [self.finding("It is long.", "nit"), self.finding("It may hang.", status="unproven")]
        self.reviewer(*small, self.finding("It never was.", status="wrong"), self.finding("Old.", "already_there"))
        passed = [
            "final check: pass",
            "- nit: app.txt:1: It is long.",
            "- unproven: app.txt:1: It may hang.",
            "- already there: app.txt:1: Old.",
            "",
        ]
        self.assertEqual((0, "\n".join(passed)), self.check())

    def test_the_judge_works_in_a_copy(self) -> None:
        self.change({"app.txt": "two\n"})
        self.check()
        copy = (self.folder / "judged-in.txt").read_text().strip()
        self.assertNotEqual(str(self.repo), copy)
        self.assertNotIn(copy, self.git("worktree", "list"))

    def test_a_stopped_check_leaves_no_copy(self) -> None:
        self.change({"app.txt": "two\n"})
        found = f"cat {self.folder}/found.json"
        self.program("claude", f'case "$*" in *how_to_show*) {found};; *) kill $PPID; sleep 5;; esac')
        self.assertIn("stopped halfway", self.tool("final_check", str(self.evidence)).stderr)
        self.assertEqual(1, len(self.git("worktree", "list").splitlines()))

    def test_no_finding_needs_no_judge(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."), suspected=0)
        self.expect("final check: pass")

    def test_a_second_round_is_about_the_fixes(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."), self.finding("It is long.", "nit"))
        self.expect("final check: fail\n- important: app.txt:1: It prints one.")
        first = self.git("rev-parse", "HEAD")
        (self.folder / "asked.txt").unlink()

        self.change({"app.txt": "one\n"})
        self.reviewer()
        self.expect("final check: fail\n- important: app.txt:1: It prints one.")
        judge = (self.folder / "judge.txt").read_text()
        self.assertIn(f"git diff {first}..HEAD", judge)
        self.assertIn("It prints one.", judge)
        self.assertNotIn("It is long.", judge)
        self.assertFalse((self.folder / "asked.txt").exists())

        self.expect("final check: stopped\n- Two fails. Show the user what is open. On a yes, add --after-person.")
        self.expect("important: app.txt:1: It prints one.")
        self.expect("final check: fail", "--after-person")
        self.expect("final check: stopped")
        self.reviewer(earlier=[{"number": 0, "fate": "fixed"}])
        self.expect("final check: pass", "--after-person")
        self.prints(
            "1 changes, 0 passed in round one, 4 reviews\n1 important confirmed\n1 nit confirmed\n1 fixed\n", "records"
        )

        self.change({"app.txt": "three\n"})
        self.expect("final check: pass")
        self.assertTrue((self.folder / "asked.txt").exists())

    def test_old_and_new_problems_are_both_kept(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."), self.finding("It hangs."))
        self.check()
        self.git("commit", "-q", "--amend", "-m", "Again")
        self.record("cat", "app.txt")
        self.reviewer(
            self.finding("It prints three."), earlier=[{"number": 0, "fate": "open"}, {"number": 1, "fate": "fixed"}]
        )
        both = "- important: app.txt:1: It prints one.\n- important: app.txt:1: It prints three.\n"
        self.assertEqual((1, f"final check: fail\n{both}"), self.check())
        self.assertTrue(self.check()[1].endswith(both))

    def test_a_fix_to_data_needs_a_comparison(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."))
        self.check()
        self.reviewer(changes_data=True)
        self.expect("It prints one.\n- important: evidence: It changes data")

    def test_the_reviewer_sees_what_was_waved_through(self) -> None:
        self.write({"verify/owner-thing.md": "Run it.\nCompare the totals.\n"}, self.settings)
        self.change({"app.txt": "two\n"})
        self.check()
        self.write({"verify/owner-thing.md": "Run it.\n"}, self.settings)
        self.write({"agents-kept": "abc12345 The name comes from the API.\n"}, self.repo / ".git")
        self.check()
        asked = (self.folder / "judge.txt").read_text()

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
        find_output = 'while [ "$1" != --output-last-message ]; do shift; done'
        judged = {"findings": [self.finding("It prints one.")], "earlier": [], "changes_data": False}
        self.write({"judged.json": json.dumps(judged)}, self.folder)
        found = json.loads((self.folder / "found.json").read_text())["structured_output"]
        self.write({"found.json": json.dumps(found)}, self.folder)
        self.program(
            "codex",
            f"""case "$(cat)" in *"You work in a throwaway copy"*) name=judged;; *) name=found;; esac
{find_output}
cat {self.folder}/$name.json > \"$2\"""",
        )

        self.expect("final check: fail\n- important: app.txt:1: It prints one.")
