from support import GuardCase


class WritePrTest(GuardCase):
    def test_a_session_gets_write_pr_before_its_first_pull_request_text(self) -> None:
        create = "gh pr create -d -a @me --title x --body y"
        cases = [
            (create, "one", True),
            (create, "one", False),
            ("gh pr edit 3 --body-file b.md", "two", True),
            ("gh pr edit 3 --add-label x", "three", False),
            (create, "", False),
        ]

        for command, session, is_given in cases:
            with self.subTest(command=command, session=session):
                self.assertEqual(is_given, "## Writing" in self.decide(command, session=session)[1])
