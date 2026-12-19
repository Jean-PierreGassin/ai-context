from support import GuardCase


class DeletesTest(GuardCase):
    def setUp(self) -> None:
        super().setUp()
        self.code = self.home / "code"
        self.git("clone", "-q", str(self.repo), str(self.code / "thing"))

    def decision(self, command: str, session: str = "one") -> str:
        return self.decide(command, session=session, cwd=str(self.code))[0]

    def test_a_session_deletes_only_repositories_it_made(self) -> None:
        made = (
            f"git clone -q {self.repo} mine",
            "git init made",
            "git init thing",
            "git -C thing worktree add -q ../tree",
        )

        for command in made:
            self.assertEqual("pass", self.decision(command))
            self.git(*command.split()[1:], at=self.code)

        for command, folder in {"gh repo clone o/named": "named", "gh repo clone o/r -- --depth 1": "r"}.items():
            self.assertEqual("pass", self.decision(command))
            self.git("init", "-q", str(self.code / folder))

        self.git("init", "-q", str(self.code / "1"))
        self.assertEqual("ask", self.decision(f"git clone {self.repo} asked && npm publish"))
        self.git("clone", "-q", str(self.repo), "asked", at=self.code)
        self.write({".amp/in/x/.git/HEAD": ""}, self.home)

        for command in ("rm -rf mine", "rm -rf made/", "rm -rf ~/.amp/in/x", "rm -rf named r tree"):
            self.assertEqual("pass", self.decision(command), command)

        for command in ("git -C thing worktree prune", "git -C thing worktree remove --force ../tree"):
            self.assertEqual("pass", self.decision(command), command)

        for command in ("rm -rf thing", "rm -rf asked", "rm -rf 1", "rm -rf ~"):
            self.assertEqual("deny", self.decision(command), command)

        self.assertEqual("deny", self.decision("rm -rf mine", "two"))
