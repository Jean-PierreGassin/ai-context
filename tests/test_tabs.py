import json
import pathlib

from support import RexCase


class TabTest(RexCase):
    def test_a_tab_moves_to_the_session_of_its_repository(self) -> None:
        self.git("worktree", "add", "-q", str(self.folder / "other"), "main")

        for home, wanted in (
            ("Thing", "--to home"),
            ("", "new thing --json -- true\nwindow move tab -s here --to made"),
        ):
            with self.subTest(wanted):
                self.rex(home=home)
                self.assertEqual(0, self.tool("pane", "move", str(self.folder / "other"), "Fix it").returncode)
                self.assertIn("window rename tab Fix it", self.asked())
                self.assertIn(wanted, self.asked())

        self.assertIn("not in a Git repository", self.tool("pane", "move", str(self.home), "x").stderr)

    def settle(self, event: str, folder: pathlib.Path, tab: str = "Window 0d615774", chat: str = "") -> str:
        (self.folder / "asked").write_text("")
        self.rex(home="Thing", tab=tab)
        done = self.tool("settle", text=json.dumps({"hook_event_name": event, "cwd": str(folder), "session_id": chat}))
        self.assertEqual((0, ""), (done.returncode, done.stderr))

        return done.stdout + self.asked()

    def test_an_unnamed_tab_follows_its_chat_and_a_named_one_stays(self) -> None:
        (self.repo / "docs").mkdir()
        moved = self.settle("CwdChanged", self.repo / "docs")
        self.assertIn("window move tab -s here --to home\n", moved)
        self.assertNotIn("rename", moved)
        self.assertNotIn("move", self.settle("CwdChanged", self.home))
        self.assertNotIn("move", self.settle("CwdChanged", self.repo, tab="Orchestrator"))

        self.assertIn("has no title", self.settle("UserPromptSubmit", self.repo))
        self.assertNotIn("has no title", self.settle("UserPromptSubmit", self.repo, tab="Orchestrator"))

        self.program("rex", "exit 1")
        event = json.dumps({"hook_event_name": "CwdChanged", "cwd": str(self.repo)})
        self.assertEqual(("", ""), (self.tool("settle", text=event).stdout, self.tool("settle", text=event).stderr))

    def test_the_view_follows_only_the_tab_on_screen(self) -> None:
        select = "-C mac do session.select session_id=home window_id=tab"

        for shown, wanted in (("host/here", True), ("host/other", False), ("", False)):
            with self.subTest(shown):
                self.program("osascript", f"echo {shown}")
                self.assertEqual(wanted, select in self.settle("CwdChanged", self.repo))

    def test_a_new_chat_replaces_the_title_an_earlier_one_gave(self) -> None:
        self.program("osascript", "exit 1")
        self.settle("UserPromptSubmit", self.repo, chat="one")
        self.tool("pane", "move", str(self.repo), "Login timeout")

        for pane, chat, tab, wanted in (
            ("mine", "one", "Login timeout", False),
            ("mine", "two", "Login timeout", True),
            ("mine", "two", "Login timeout", False),
            ("beside", "other", "Login timeout", False),
            ("mine", "two", "Login timeout", False),
            ("mine", "three", "By hand", False),
        ):
            with self.subTest(pane=pane, chat=chat, tab=tab):
                self.environment["REX_BLOCK"] = pane
                said = self.settle("UserPromptSubmit", self.repo, tab=tab, chat=chat)
                self.assertEqual(wanted, "from an earlier chat" in said)

    def test_a_title_the_user_typed_stays(self) -> None:
        for tab, title, wanted in (
            ("Window 0d615774", "Login timeout", True),
            ("Login timeout", "Other work", True),
            ("By hand", "Third thing", False),
        ):
            with self.subTest(tab):
                self.rex(home="Thing", tab=tab)
                self.tool("pane", "move", str(self.repo), title)
                self.assertEqual(wanted, f"window rename tab {title}" in self.asked())

    def test_a_title_says_what_the_chat_is_for(self) -> None:
        self.rex(home="Thing")

        for title in (
            "KEY-12 Login timeout",
            "key-12",
            "Fix KEY26-71",
            "#1234 Login",
            "Make the login wait a bit longer",
        ):
            self.assertIn("without a ticket number", self.tool("pane", "move", str(self.repo), title).stderr)

    def test_a_title_names_the_amp_thread_with_and_without_a_pane(self) -> None:
        self.program("amp", f'echo "$*" >> {self.folder}/amp')
        self.environment["AMP_CURRENT_THREAD_ID"] = "T-1"
        self.assertEqual(0, self.tool("pane", "move", str(self.home), "Login timeout").returncode)
        self.rex(home="Thing")
        self.assertEqual(0, self.tool("pane", "move", str(self.repo), "Fix it").returncode)
        self.assertEqual(0, self.tool("pane", "move", str(self.repo)).returncode)
        self.assertEqual(
            "threads rename T-1 Login timeout\nthreads rename T-1 Fix it\n", (self.folder / "amp").read_text()
        )
        self.assertIn("window rename tab Fix it", self.asked())

    def test_a_thread_that_keeps_its_title_says_why_and_the_tab_still_gets_it(self) -> None:
        self.environment["AMP_CURRENT_THREAD_ID"] = "T-1"
        self.rex(home="Thing")
        missing = self.tool("pane", "move", str(self.repo), "Fix it")
        self.program("amp", "echo no access >&2; exit 1")
        refused = self.tool("pane", "move", str(self.repo), "Fix it")

        for done, why in ((missing, "No such file"), (refused, "no access")):
            self.assertEqual(1, done.returncode)
            self.assertRegex(done.stderr, rf"^The thread keeps its title: .*{why}")

        self.assertEqual(2, self.asked().count("window rename tab Fix it"))
