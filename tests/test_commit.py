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

    def test_a_commit_after_a_change_on_the_same_line_runs_alone(self) -> None:
        self.write({"b.ts": "const b = 1;\n", "app.txt": "two\n"})
        self.assertRegex(str(self.decide("git stash pop && git commit -am x")), "deny.*own command")
        self.expect(
            "deny",
            "printf 'const a = 1; // b' > a.ts && git add a.ts && git commit -m x",
            "cat > a.ts <<'EOF'\nconst a = 1; // b\nEOF\ngit add a.ts && git commit -m x",
            "sed -i s/two/three/ app.txt && git commit -am x",
            "git switch -c fix main && git commit -am x",
            "git diff > new.ts && git add new.ts && git commit -m x",
        )
        self.expect(
            "pass",
            "git status && git switch -c fix && git add b.ts && git commit -m x",
            "git add b.ts && git commit -m \"$(cat <<'EOF'\nx > y\nEOF\n)\"",
            "rex run -- git commit -am x",
            "git add b.ts && git commit -m a && git commit --allow-empty -m b",
            "git stash list && git remote -v && git ls-files && git commit --allow-empty -m x",
            "git log --oneline | head -3 && git diff --stat | wc -l && git commit --allow-empty -m x",
        )

    def test_a_first_commit_passes(self) -> None:
        self.git("init", "-q", str(self.folder / "new"))
        self.expect("pass", f"cd {self.folder}/new && git commit --allow-empty -m first")
        self.expect("pass", "cd - && git commit --allow-empty -m first")

    def test_only_the_user_keeps_a_finding(self) -> None:
        self.write({"a.ts": "const a = 1; // b\n"})
        self.git("add", "-A")
        finding = self.decide("git commit -m x")[1].splitlines()[1].split()[0]
        self.write({"agents-kept": f"{finding} the licence\n"}, self.repo / ".git")
        self.expect("deny", "git commit -m x")
        decision, reason = self.decide(f"python3 ~/.agents/tools/style.py allow {finding} the licence")
        self.assertEqual("ask", decision)
        self.assertIn(f"Keep `{finding} a.ts:1 comment", reason)
        allow_list = "~/.config/agents/style-allowed"
        self.expect("deny", f"echo 'owner/thing {finding} x' >> {allow_list}", f"sed -i 1d {allow_list}")
        self.expect("pass", f"cat {allow_list}", f"cat > notes.md <<'EOF'\nWe keep {allow_list} now.\nEOF")
        self.write({"style-allowed": f"owner/thing {finding} the licence\n"}, self.settings)
        self.expect("pass", "git commit -m x")
