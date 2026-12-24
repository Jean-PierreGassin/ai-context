import json

from support import GuardCase


class MergeTest(GuardCase):
    def setUp(self) -> None:
        super().setUp()
        self.head = self.git("rev-parse", "HEAD")
        self.view("SUCCESS")

    def view(self, *states: str, body: str = "") -> None:
        answer = json.dumps(
            {
                "headRefOid": self.head,
                "statusCheckRollup": [{"name": f"job {s}", "conclusion": s} for s in states],
                "body": body,
            }
        )
        self.program("gh", f"case \"$*\" in 'pr view 3 '*) echo '{answer}';; esac")

    def passed(self, level: str, reason: str = "no risk rule covers app.txt, so it defaults to L2") -> None:
        record = json.dumps({"commit": self.head, "verdict": "pass", "level": level, "reason": reason})
        self.write({"final-check/head.json": record}, self.state)

    def test_a_merge_needs_green_checks_and_a_final_check(self) -> None:
        self.explain("no passing final check", "gh pr merge 3 --squash")
        self.explain("no passing final check", "gh pr ready 3")
        self.passed("L2", reason="")
        self.explain("gives no reason for L2. Rerun it", "gh pr merge 3 --squash")
        self.expect("deny", "gh pr merge 3 --squash")
        self.passed("L3")
        self.explain("It is L3", "gh pr merge 3 --squash")
        self.expect("ask", "gh pr merge 3 --squash")
        self.passed("L2")
        self.explain("It is L2 because no risk rule covers app.txt, so it defaults to L2.", "gh pr ready 3")
        self.passed("L1")
        self.explain("not in merge-allowed.", "gh pr merge 3 --squash")
        self.expect("ask", "gh pr merge 3 --squash")
        self.write({"merge-allowed": "Owner/Thing\n"}, self.settings)
        self.expect("pass", "gh pr merge 3 --squash", "gh pr ready 3", "gh pr merge 3 >/dev/null")
        self.view()
        self.expect("pass", "gh pr merge 3", "gh pr merge --disable-auto 3", "gh pr merge --undo 3")
        self.view("SUCCESS", body="- [x] Run it")
        self.expect("pass", "gh pr ready 3")

        for mark in ("-", "*", "+", "1.", "2)", "> -"):
            self.view("SUCCESS", body=f"{mark} [ ] Run it")
            self.explain("open checkboxes", "gh pr merge 3 --squash")
            self.expect("deny", "gh pr merge 3 --squash")

        self.explain("open checkboxes", "gh pr ready 3")
        self.view("FAILURE")
        self.explain("not green", "gh pr merge 3 --squash")

        for path in (".circleci/config.yml", ".github/workflows/check.yml"):
            self.commit({path: "on: push\n", "sub/a.txt": path})
            self.head = self.git("rev-parse", "HEAD")
            self.git("rm", "-q", path)
            self.view()
            self.passed("L1")
            self.explain("checks do not exist", "cd sub && gh pr merge 3")

        self.head = "1" * 40
        self.view()
        self.passed("L1")
        self.explain("head commit is not here", "gh pr merge 3")
        self.explain("by its number", 'gh pr merge "$(gh pr view --json number)"')

    def test_a_full_send_repository_merges_without_a_final_check_or_a_question(self) -> None:
        self.write({"full-send": "Owner/Thing\n"}, self.settings)
        self.expect("pass", "gh pr merge 3 --squash", "gh pr ready 3", "gh pr create --draft --fill -a @me")
        self.passed("L3")
        self.expect("pass", "gh pr merge 3 --squash")
        self.view("FAILURE")
        self.explain("not green", "gh pr merge 3 --squash")
        self.view("SUCCESS", body="- [ ] Run it")
        self.explain("open checkboxes", "gh pr merge 3 --squash")

    def test_ready_waits_for_no_check_and_asks_about_a_failed_one(self) -> None:
        self.write({"merge-allowed": "Owner/Thing\n"}, self.settings)
        self.passed("L1")
        self.view("SUCCESS", "")
        self.expect("pass", "gh pr ready 3")
        self.explain("not green", "gh pr merge 3")
        self.view("SUCCESS", "", "FAILURE", "CANCELLED")
        self.explain("These checks failed: job CANCELLED, job FAILURE.", "gh pr ready 3")
        self.expect("ask", "gh pr ready 3")
        self.expect("deny", "gh pr merge 3")
        self.passed("L3")
        self.explain("job FAILURE. It is L3 because no risk rule covers", "gh pr ready 3")
        self.write({"full-send": "Owner/Thing\n"}, self.settings)
        self.expect("ask", "gh pr ready 3")
        self.view("FAILURE", body="- [ ] Run it")
        self.expect("deny", "gh pr ready 3")

    def test_a_merge_request_has_the_same_gate(self) -> None:
        def glab(status: str, body: str = "") -> None:
            pipeline = json.dumps({"status": status}) if status else "null"
            answer = f'{{"sha": "{self.head}", "head_pipeline": {pipeline}, "description": "{body}"}}'
            self.program("glab", f"case \"$*\" in 'mr view 3 --output json') echo '{answer}';; esac")

        glab("success")
        self.write({"merge-allowed": "Owner/Thing\n"}, self.settings)
        self.explain("no passing final check", "glab mr merge 3")
        self.passed("L2")
        self.explain("It is L2", "glab mr merge 3")
        self.expect("ask", "glab mr merge 3")
        self.passed("L0")
        self.expect("pass", "glab mr merge 3")
        glab("failed")
        self.explain("not green", "glab mr merge 3")
        glab("success", "- [ ] Run it")
        self.explain("open checkboxes", "glab mr merge 3")
        glab("")
        self.expect("pass", "glab mr merge 3")
        self.explain("unreadable", "glab mr merge 4")
        self.expect("pass", "glab mr merge -m 'Ship it' 3", "glab mr accept 3 --squash")
        self.explain("unreadable", "glab mr merge 3 -R other/proj")
        glab("failed")
        self.explain("not green", "glab mr accept 3")
        self.expect("pass", "glab issue create -t 'fix mr merge bug'", "glab mr note 3 -m 'please mr merge'")
