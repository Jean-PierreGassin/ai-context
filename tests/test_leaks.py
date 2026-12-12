from support import GuardCase


class LeaksTest(GuardCase):
    def test_a_public_push_keeps_secrets_in(self) -> None:
        self.write({"public-denylist": "acme corp\n"}, self.settings)
        self.program("gh", "echo PUBLIC")
        self.commit({"notes.txt": "for Acme Corp\n", ".env": "KEY=1\n", "key.txt": "ghp_" + "a" * 36 + "\n"})
        decision, reason = self.decide("git push -u origin feature")

        self.assertEqual("deny", decision)
        self.assertIn("the private term Acme Corp", reason)
        self.assertIn("the file .env", reason)
        self.assertIn("a secret starting ghp_aaaa", reason)

        self.write({"secret.txt": "ghp_" + "b" * 36}, self.folder)

        for command in ("gh gist create {}", "gh pr edit 3 --body-file={}", 'gh pr edit 3 --body "$(cat {})"'):
            self.assertIn("ghp_bbbb", self.decide(command.format(self.folder / "secret.txt"))[1])

        self.assertIn("ghp_aaaa", self.decide("git switch -c fix && git push -u origin fix")[1])

        self.git("switch", "-q", "main")
        self.assertIn("ghp_aaaa", self.decide("git switch feature && git push")[1])
        self.git("switch", "-q", "feature")

        self.git("push", "-q", "origin", "feature")
        self.git("remote", "add", "public", "git@github.com:owner/public.git")
        self.program("gh", 'case "$*" in *owner/public*) echo PUBLIC;; *) echo PRIVATE;; esac')
        self.assertIn("in owner/public", self.decide("git push public feature")[1])

        self.program("gh", "echo PRIVATE")
        self.assertEqual("pass", self.decide("git push -u origin feature")[0])

    def test_private_terms_are_found_in_any_text(self) -> None:
        self.write({"public-denylist": "acme corp\n"}, self.settings)
        self.program("gh", 'case "$*" in "pr view"*) ;; *acme/private*) echo PRIVATE;; *) echo PUBLIC;; esac')

        self.git("init", "-q", str(self.folder / "new"))
        self.write({"key.txt": "ghp_" + "a" * 36}, self.folder / "new")
        first = f"cd {self.folder}/new && git add -A && git commit -m x"
        self.assertIn("ghp_", self.decide(f"{first} && git push -u origin main")[1])
        self.assertIn("ghp_", self.decide(f"{first} && gh repo create a/b --public --source . --push")[1])

        for command in (
            "gh pr create --draft --title x --body 'Acme Corp, see https://github.com/acme/private/pull/3'",
            "gh api repos/me/public/issues -f title=x -f body='Acme Corp'",
            "git commit --allow-empty -m 'for Acme Corp' && git push -u origin feature",
            "git push origin 'HEAD:for-Acme Corp'",
            "gh pr merge 3 --subject 'for Acme Corp'",
        ):
            with self.subTest(command):
                self.assertIn("Acme Corp", self.decide(command)[1])

    def test_a_push_typed_by_hand_is_checked(self) -> None:
        self.program("gh", "echo PUBLIC")
        line = f"refs/heads/feature {self.commit({'notes.txt': 'for Acme Corp'})} refs/heads/feature {'0' * 40}\n"
        self.assertEqual(0, self.tool("leaks", "origin", text=line).returncode)
        self.write({"public-denylist": "acme corp\n"}, self.settings)
        self.assertIn("the private term Acme Corp", self.tool("leaks", "origin", text=line).stderr)
        self.assertEqual("", self.tool("leaks", "origin", text=f"(delete) {'0' * 40} refs/heads/a x\n").stderr)

    def test_taking_a_private_term_out_can_be_pushed(self) -> None:
        self.program("gh", "echo PUBLIC")
        self.commit({"notes.txt": "for Acme Corp\n"})
        self.git("push", "-q", "origin", "feature")
        self.write({"public-denylist": "acme corp\n"}, self.settings)
        self.commit({"notes.txt": "\n"})

        self.assertEqual("pass", self.decide("git push origin feature")[0])
