from support import GuardCase


class CommitTest(GuardCase):
    def test_a_commit_runs_the_configured_checks(self) -> None:
        self.write({"commit": "lint Owner/* *.txt ! grep -n bad $FILES\n"}, self.settings)
        self.write({"app.txt": "bad\n"})
        self.assertRegex(str(self.decide("git commit -am x")), "deny.*bad")
        self.write({"app.txt": "fine\n"})
        self.expect("pass", "git commit -am x")

    def test_only_the_committed_files_are_checked(self) -> None:
        self.write({"a.ts": "const a = 1; // b\n", "b.ts": "const b = 1;\n", "app.txt": "two\n"})
        self.write({"sub/c.ts": "const a = 1; // b\n"})
        self.expect("pass", "git commit -am x", "git add b.ts && git commit -m x", "git commit --allow-empty -m x")
        self.expect(
            "deny",
            "git add -A && git commit -m x",
            "git commit -m x a.ts",
            "cd sub && git add c.ts && git commit -m x",
            'cd "$(git rev-parse --show-toplevel)" && git add a.ts && git commit -m x',
        )

    def test_a_first_commit_passes(self) -> None:
        self.git("init", "-q", str(self.folder / "new"))
        self.expect("pass", f"cd {self.folder}/new && git commit --allow-empty -m first")
        self.expect("pass", "cd - && git commit --allow-empty -m first")

    def test_a_kept_finding_passes(self) -> None:
        self.write({"a.ts": "const a = 1; // b\n"})
        self.git("add", "-A")
        finding = self.decide("git commit -m x")[1].splitlines()[1].split()[0]
        self.write({"agents-kept": f"{finding} the licence\n"}, self.repo / ".git")
        self.expect("pass", "git commit -m x")
