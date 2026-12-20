import json
import os

from support import CheckCase


class FinalCheckTest(CheckCase):
    def test_a_pass_belongs_to_one_commit(self) -> None:
        self.change({"app.txt": "two\n"})
        self.assertEqual((0, "final check: pass\n"), self.check())
        self.prints("final check passed", "risk")

        self.commit({"app.txt": "three\n"})
        self.prints("final check missing", "risk")
        self.expect("run.txt is older than the commit")

    def test_the_check_starts_no_agent(self) -> None:
        for name in ("amp", "claude", "codex"):
            self.program(name, f"touch {self.folder}/started")

        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."))
        self.expect("final check: fail")
        self.assertFalse((self.folder / "started").exists())
        self.assertEqual(["find-bugs", "find-goal", "find-rules", "verify"], sorted(self.briefs))
        self.assertIn(f"git checkout --quiet --detach {self.git('rev-parse', 'HEAD')}", self.briefs["verify"])
        self.assertIn(str(self.evidence / "review" / "bugs.json"), self.briefs["verify"])
        self.assertIn(
            f"Finish by writing your whole answer to {self.evidence}/review/goal.json", self.briefs["find-goal"]
        )
        self.assertFalse((self.evidence / "review").exists())

    def test_answers_count_only_when_they_fit_their_commit(self) -> None:
        self.change({"app.txt": "two\n"})
        self.answers = {}
        self.expect("final check: review needed")
        self.prints("final check missing", "risk")
        review = self.evidence / "review"
        self.write({"bugs.json": json.dumps({"findings": []}), "goal.json": "{}"}, review)
        self.expect(f"No answer that fits for {review}/find-bugs.md: start its subagent.")
        self.expect(f"No answer that fits for {review}/find-rules.md")

        answers = [self.reviewer(self.finding("It prints one.")), self.answers][1]
        self.write({"verify.json": json.dumps(answers["verify"])}, review)
        os.utime(review / "verify.json", (0, 0))
        self.write({f"{angle}.json": json.dumps(answers["find"]) for angle in ("bugs", "goal", "rules")}, review)
        self.expect(f"No answer that fits for {review}/verify.md")

        self.change({"app.txt": "three\n"})
        self.reviewer()
        self.write({f"{angle}.json": json.dumps(self.answers["find"]) for angle in ("bugs", "goal", "rules")}, review)
        self.expect("final check: pass")
        self.assertIn("find-bugs", self.briefs)

    def test_untidy_work_is_not_judged(self) -> None:
        self.change({"app.txt": "two\n"})
        self.write({"app.txt": "three\n"})
        self.expect("Commit everything first")

        self.change({"a.ts": "const a = 1; // b\n"})
        self.expect("a.ts:1 comment")

    def test_a_changed_calculation_needs_a_comparison(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(is_changing_data=True)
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

    def test_no_finding_needs_no_judge(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."), suspected=0)
        self.expect("final check: pass")

    def test_a_second_round_is_about_the_fixes(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."), self.finding("It is long.", "nit"))
        self.expect("final check: fail\n- important: app.txt:1: It prints one.")
        first = self.git("rev-parse", "HEAD")

        self.change({"app.txt": "one\n"})
        self.reviewer()
        stuck = "final check: stopped\n- A fix left the same problem open. Show the user. On a yes, add --after-person."
        self.expect(f"{stuck}\n- important: app.txt:1: It prints one.")
        self.assertEqual(["verify"], [*self.briefs])
        judge = self.briefs["verify"]
        self.assertIn(f"git diff {first}..HEAD", judge)
        self.assertIn("It prints one.", judge)
        self.assertNotIn("It is long.", judge)

        self.expect(stuck)
        self.expect("important: app.txt:1: It prints one.")
        self.expect(stuck, "--after-person")
        self.expect("final check: stopped")
        self.reviewer(earlier=[{"number": 0, "fate": "fixed"}])
        self.expect("final check: pass", "--after-person")
        self.prints(
            "1 changes, 0 passed in round one, 4 reviews\n1 important confirmed\n1 nit confirmed\n1 fixed\n", "records"
        )

        self.change({"app.txt": "three\n"})
        self.expect("final check: pass")
        self.assertIn("find-bugs", self.briefs)

    def test_rounds_go_on_while_each_fixes_something(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."))
        self.expect("final check: fail")
        self.change({"app.txt": "one\n"})
        self.reviewer(self.finding("It hangs."), earlier=[{"number": 0, "fate": "fixed"}])
        self.expect("final check: fail\n- important: app.txt:1: It hangs.")
        self.change({"app.txt": "1\n"})
        self.reviewer(earlier=[{"number": 0, "fate": "fixed"}])
        self.expect("final check: pass")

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
        stuck = "- A fix left the same problem open. Show the user. On a yes, add --after-person.\n"
        self.assertEqual((1, f"final check: stopped\n{stuck}{both}"), self.check())
        self.assertTrue(self.check()[1].endswith(both))

    def test_a_fix_to_data_needs_a_comparison(self) -> None:
        self.change({"app.txt": "two\n"})
        self.reviewer(self.finding("It prints one."))
        self.check()
        self.reviewer(is_changing_data=True)
        self.expect("It prints one.\n- important: evidence: It changes data")

    def test_the_reviewer_sees_what_was_waved_through(self) -> None:
        self.write({"verify/owner-thing.md": "Run it.\nCompare the totals.\n"}, self.settings)
        self.change({"app.txt": "two\n"})
        self.check()
        self.write({"verify/owner-thing.md": "Run it.\n"}, self.settings)
        self.change({"app.txt": "three\n"})
        self.check()

        for brief in self.briefs.values():
            self.assertIn("removed since the last passed check:\nCompare the totals.", brief)
            self.assertIn(f"Repository: {self.repo}", brief)
            self.assertIn(str(self.evidence / "run.txt"), brief)
