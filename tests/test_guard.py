import json

from support import GuardCase

DECISIONS = {
    "deny": [
        "git commit --no-verify -m x",
        "git commit -anm x",
        "git -C . push --no-verify",
        "HUSKY=0 git commit -m x",
        "git -c core.hooksPath=/dev/null commit -m x",
        "git -c core.hooksPath=/nowhere commit -m x",
        "git config core.hooksPath /dev/null",
        "git config --unset --local core.hooksPath",
        "export HUSKY=0; git commit -m x",
        "bash -c 'git commit --no-verify -m x'",
        "rm -rf ~",
        "rm -rf ~/code/thing",
        'D="$HOME"; rm -rf "$D"',
        "cd ~/code && rm -rf thing",
        "rm -rf ../..",
        "cat <(rm -rf ~)",
        'cd "$(git rev-parse --show-toplevel)" && git commit --no-verify -m x',
        "find ~ -delete",
        "find -L ~ -delete",
        "HUSKY=0; export HUSKY; git commit -m x",
        "sudo -u root rm -rf ~",
        "timeout 5 rm -rf ~",
        "echo x | xargs -n 1 rm -rf ~",
    ],
    "ask": [
        "git push origin main",
        "git switch main && git push origin @",
        "git switch main && git push -o ci.skip origin",
        "gh repo delete a/b --yes",
        "gh api -X DELETE repos/a/b",
        "git push origin HEAD:main",
        "git push --force-with-lease",
        "git push origin +feature",
        "git push --tags",
        "git switch main && git merge feature && git push",
        "gh pr comment 3 -b '@alice review'",
        "gh pr comment 3 -b '@kai review'",
        "git tag v5 && git push origin v5",
        "git switch main && git checkout -- app.txt && git push",
        "git push --all origin",
        "git push origin v1.2.3",
        "gh pr merge 3",
        "gh pr -R a/b merge 3",
        "gh pr create --title x --body y",
        "gh pr close 3 --comment hello",
        "gh api -XPUT repos/a/b/pulls/3/merge",
        "gh api repos/a/b/issues/3/comments -fbody=hello",
        "gh pr ready 3",
        "git push origin HEAD:refs/tags/v2",
        "gh pr edit 3 --add-reviewer=alice",
        "gh repo create a/b --public --source . --push",
        "git switch -c fix && cd ~/code/thing && git push",
        "gh pr new --title x --body y",
        "gh api repos/a/b/pulls -f title=x -f head=f -f base=main",
        "gh release upload v1 key.txt",
        'git push origin "$(git rev-parse HEAD):main"',
        "gh api -iXPUT repos/a/b/pulls/3/merge",
        "gh api graphql -f query='mutation { addPullRequestReviewThreadReply(input: {}) { id } }'",
        'git switch main && git push origin "$(git branch --show-current)"',
        "gh pr comment 3 -b hello",
        "gh pr review 3 --approve",
        "gh release create v1",
        "gh workflow run deploy.yml",
        "gh api -X POST repos/a/b/issues/3/comments -f body=hello",
        "npm publish",
        "python3 ~/.agents/tools/final_check.py /tmp/x --after-person",
    ],
    "pass": [
        "git push -u origin feature",
        "git push origin feature 2>/dev/null # keep main",
        f"git commit --allow-empty -m '/{'long' * 80}/'",
        'git push -u origin "$(git branch --show-current)"',
        "gh api graphql -f query='mutation { resolveReviewThread(input: {}) { id } }'",
        "git switch -c fix main && git push -u origin HEAD",
        "gh pr create --draft --title x --body 'Explains `git push --force` and $(rm -rf ~)'",
        'gh pr create --draft --title x --body "Explains \\`rm -rf ~\\`"',
        "git config core.hooksPath .githooks",
        "git config --get core.hooksPath",
        "gh pr close 3",
        "git status",
        "git commit -m 'explain --no-verify' --allow-empty",
        "echo 'git push --force'",
        "gh pr create --draft --title x --body \"$(cat <<'EOF'\ngit push --force origin main\nrm -rf ~\nEOF\n)\"",
        "gh pr comment 3 -b '@reviewbot review'",
        "gh api repos/a/b/pulls/3/comments",
        "grep -rn no-verify .",
        "rm -rf node_modules dist",
        "rm -rf ~/code/thing/build",
        'D=$(mktemp -d); rm -rf "$D/copy"',
    ],
}


class GuardTest(GuardCase):
    def setUp(self) -> None:
        super().setUp()
        (self.home / "code").mkdir()
        self.git("clone", "-q", str(self.repo), str(self.home / "code" / "thing"))
        self.commit({".githooks/pre-commit": "true\n"})
        self.git("tag", "v1.2.3")

    def test_decisions(self) -> None:
        self.program("gh", 'case "$*" in *users/reviewbot*) echo Organization;; *users/*) echo User;; esac')

        for wanted, commands in DECISIONS.items():
            for command in commands:
                with self.subTest(command):
                    self.assertEqual(wanted, self.decide(command)[0])

    def test_codex_cannot_ask_so_it_is_told_to_hand_over_the_command(self) -> None:
        decision, reason = self.decide("git push origin main", "codex")

        self.assertEqual("deny", decision)
        self.assertIn("Give the user the exact command", reason)

    def test_a_merge_where_it_is_allowed_needs_green_checks_and_a_final_check(self) -> None:
        self.write({"merge-allowed": "Owner/Thing\n"}, self.settings)
        head = self.git("rev-parse", "HEAD")
        view = {"headRefOid": head, "statusCheckRollup": [{"conclusion": "FAILURE"}]}
        self.program("gh", f"echo '{json.dumps(view)}'")
        self.assertIn("not green", self.decide("gh pr merge 3 --squash")[1])

        view["statusCheckRollup"] = [{"conclusion": "SUCCESS"}]
        self.program("gh", f"echo '{json.dumps(view)}'")
        self.assertIn("no passing final check", self.decide("gh pr merge 3 --squash")[1])

        self.write({"final-check/1.json": json.dumps({"commit": head, "verdict": "pass", "level": "L1"})}, self.state)
        self.assertEqual("pass", self.decide("gh pr merge 3 --squash")[0])

        self.write({"final-check/2.json": json.dumps({"commit": head, "verdict": "pass", "level": "L2"})}, self.state)
        self.assertEqual("ask", self.decide("gh pr merge 3 --squash")[0])
        self.assertEqual("ask", self.decide("gh pr ready 3")[0])
        view["statusCheckRollup"] = []
        self.program("gh", f"case \"$*\" in 'pr view 3 '*) echo '{json.dumps(view)}';; esac")
        self.assertIn("no checks", self.decide("gh pr merge 3 >/dev/null")[1])
        self.assertIn("by its number", self.decide('gh pr merge "$(gh pr view --json number)"')[1])

    def test_a_commit_runs_the_configured_checks_on_the_files_in_it(self) -> None:
        self.write(
            {"commit": "lint Owner/* *.txt grep -L forbidden $FILES | grep . && ! grep -n forbidden $FILES\n"},
            self.settings,
        )
        self.write({"app.txt": "forbidden\n"})
        decision, reason = self.decide("git commit -am x")

        self.assertEqual("deny", decision)
        self.assertIn("forbidden", reason)

        self.write({"app.txt": "fine\n"})
        self.assertEqual("pass", self.decide("git commit -am x")[0])

    def test_only_the_files_in_the_commit_are_checked(self) -> None:
        self.write({"a.ts": "const total = 1; // count\n", "b.ts": "const sum = 1;\n", "app.txt": "two\n"})

        self.assertEqual("pass", self.decide("git commit -am x")[0])
        self.assertEqual("pass", self.decide("git add b.ts && git commit -m x")[0])
        self.assertEqual("deny", self.decide("git add -A && git commit -m x")[0])
        self.assertEqual("deny", self.decide("git commit -m x a.ts")[0])
        self.assertEqual("pass", self.decide("git commit --allow-empty -m x")[0])

        self.write({"sub/c.ts": "const total = 1; // count\n"})
        self.assertEqual("deny", self.decide("cd sub && git add c.ts && git commit -m x")[0])
        top = 'cd "$(git rev-parse --show-toplevel)"'
        self.assertEqual("deny", self.decide(f"{top} && git add a.ts && git commit -m x")[0])

    def test_the_first_commit_of_a_new_repository_passes(self) -> None:
        self.git("init", "-q", str(self.folder / "new"))

        self.assertEqual("pass", self.decide(f"cd {self.folder}/new && git commit --allow-empty -m first")[0])
        self.assertEqual("pass", self.decide("cd - && git commit --allow-empty -m first")[0])

    def test_a_kept_finding_lets_the_commit_through(self) -> None:
        self.write({"a.ts": "const total = 1; // count\n"})
        self.git("add", "-A")
        decision, reason = self.decide("git commit -m x")
        self.assertEqual("deny", decision)

        finding = reason.splitlines()[1].split()[0]
        self.write({"agents-kept": f"{finding} the licence asks for it\n"}, self.repo / ".git")
        self.assertEqual("pass", self.decide("git commit -m x")[0])
