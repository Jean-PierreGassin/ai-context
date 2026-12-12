import json
import re

from support import GuardCase

DECISIONS = {
    "deny": r"""
git commit --no-verify -m x  git commit -anm x  git -C . push --no-verify  HUSKY=0 git commit -m x
git -c core.hooksPath=/dev/null commit -m x  git -c core.hooksPath=/nowhere commit -m x
git config core.hooksPath /dev/null  git config --unset --local core.hooksPath
export HUSKY=0; git commit -m x  bash -c 'git commit --no-verify -m x'  rm -rf ~  rm -rf ~/code/thing
D="$HOME"; rm -rf "$D"  cd ~/code && rm -rf thing  rm -rf ../..  cat <(rm -rf ~)
cd "$(git rev-parse --show-toplevel)" && git commit --no-verify -m x  find ~ -delete  find -L ~ -delete
HUSKY=0; export HUSKY; git commit -m x  sudo -u root rm -rf ~  timeout 5 rm -rf ~
echo x | xargs -n 1 rm -rf ~
""",
    "ask": r"""
git push origin main  git switch main && git push origin @  git switch main && git push -o ci.skip origin
gh repo delete a/b --yes  gh api -X DELETE repos/a/b  git push origin HEAD:main
git push --force-with-lease  git push origin +feature  git push --tags
git switch main && git merge feature && git push  gh pr comment 3 -b '@alice review'
gh pr comment 3 -b '@kai review'  git tag v5 && git push origin v5
git switch main && git checkout -- app.txt && git push  git push --all origin  git push origin v1.2.3
gh pr merge 3  gh pr -R a/b merge 3  gh pr create --title x --body y  gh pr close 3 --comment hello
gh api -XPUT repos/a/b/pulls/3/merge  gh api repos/a/b/issues/3/comments -fbody=hello  gh pr ready 3
git push origin HEAD:refs/tags/v2  gh pr edit 3 --add-reviewer=alice
gh repo create a/b --public --source . --push  git switch -c fix && cd ~/code/thing && git push
gh pr new --title x --body y  gh api repos/a/b/pulls -f title=x -f head=feature -f base=main
gh release upload v1 key.txt  git push origin "$(git rev-parse HEAD):main"
gh api -iXPUT repos/a/b/pulls/3/merge
gh api graphql -f query='mutation { addPullRequestReviewThreadReply(input: {}) { id } }'
git switch main && git push origin "$(git branch --show-current)"  gh pr comment 3 -b hello
gh pr review 3 --approve  gh release create v1  gh workflow run deploy.yml
gh api -X POST repos/a/b/issues/3/comments -f body=hello  npm publish
python3 ~/.agents/tools/final_check.py /tmp/x --after-person
""",
    "pass": r"""
git push -u origin feature  git push origin feature 2>/dev/null # keep main
git push -u origin "$(git branch --show-current)"
gh api graphql -f query='mutation { resolveReviewThread(input: {}) { id } }'
git switch -c fix main && git push -u origin HEAD
gh pr create --draft --title x --body 'Explains `git push --force` and $(rm -rf ~)'
gh pr create --draft --title x --body "Explains \`rm -rf ~\`"  git config core.hooksPath .githooks
git config --get core.hooksPath  gh pr close 3  git status
git commit -m 'explain --no-verify' --allow-empty  echo 'git push --force'
gh pr comment 3 -b '@reviewbot review'  gh api repos/a/b/pulls/3/comments  grep -rn no-verify .
rm -rf node_modules dist  rm -rf ~/code/thing/build  D=$(mktemp -d); rm -rf "$D/copy"
""",
}


class GuardTest(GuardCase):
    def setUp(self) -> None:
        super().setUp()
        (self.home / "code").mkdir()
        self.git("clone", "-q", str(self.repo), str(self.home / "code" / "thing"))
        self.commit({".githooks/pre-commit": "true\n"})
        self.git("tag", "v1.2.3")
        self.head = self.git("rev-parse", "HEAD")
        self.view([{"conclusion": "SUCCESS"}])

    def view(self, checks: list[dict]) -> None:
        answer = json.dumps({"headRefOid": self.head, "statusCheckRollup": checks})
        people = "*users/reviewbot*) echo Organization;; *users/*) echo User;;"
        self.program("gh", f"case \"$*\" in {people} 'pr view 3 '*) echo '{answer}';; esac")

    def passed(self, level: str) -> None:
        record = json.dumps({"commit": self.head, "verdict": "pass", "level": level})
        self.write({f"final-check/{level}.json": record}, self.state)

    def test_decisions(self) -> None:
        self.passed("L2")

        for wanted, commands in DECISIONS.items():
            for command in re.split(r"\s{2,}|\n", commands.strip()):
                with self.subTest(command):
                    self.assertEqual(wanted, self.decide(command)[0])

        for command in (
            f"git commit --allow-empty -m '/{'long' * 80}/'",
            "gh pr create --draft --title x --body \"$(cat <<'EOF'\ngit push --force origin main\nrm -rf ~\nEOF\n)\"",
        ):
            self.assertEqual("pass", self.decide(command)[0])

    def test_a_connector_cannot_open_a_pull_request(self) -> None:
        event = '{"tool_name": "mcp__codex_apps__github__create_pull_request"}'

        for agent in ("claude", "codex"):
            self.assertIn('"deny"', self.tool("guard", agent, text=event).stdout)

    def test_codex_hands_the_command_over(self) -> None:
        self.assertRegex(str(self.decide("git push origin main", "codex")), "deny.*Give the user the exact command")

    def test_no_pull_request_before_a_pass(self) -> None:
        opening = """gh pr create --draft --title x --body y
gh pr new -d -H me:feature
gh pr ready 3
gh api repos/a/b/pulls -f title=x -f head=feature
gh api graphql -f query='mutation { createPullRequest(input: {}) { id } }'
glab mr create --draft
glab api projects/1/merge_requests -f source_branch=feature"""
        unproven = [self.decide(command)[1] for command in opening.split("\n")]
        self.assertTrue(all("Run: python3 ~/.agents/tools/final_check.py" in reason for reason in unproven), unproven)
        self.assertEqual("pass", self.decide("gh api repos/a/b/pulls")[0])
        self.passed("L1")
        self.assertNotIn("final_check", str([self.decide(command) for command in opening.split("\n")]))
        self.assertEqual("pass", self.decide("glab mr create --draft")[0])
        self.assertEqual("deny", self.decide("git commit --allow-empty -m x && gh pr create --draft")[0])
        self.assertEqual("deny", self.decide("git switch main && gh pr create --draft")[0])

    def test_a_merge_needs_green_checks_and_a_final_check(self) -> None:
        self.assertIn("no passing final check, and its checks are green", self.decide("gh pr merge 3")[1])
        self.write({"merge-allowed": "Owner/Thing\n"}, self.settings)
        self.assertIn("no passing final check", self.decide("gh pr merge 3 --squash")[1])
        self.passed("L1")
        self.assertEqual("pass", self.decide("gh pr merge 3 --squash")[0])
        self.view([{"conclusion": "FAILURE"}])
        self.assertIn("not green", self.decide("gh pr merge 3 --squash")[1])
        self.view([])
        self.assertIn("checks do not exist", self.decide("gh pr merge 3 >/dev/null")[1])
        self.assertIn("by its number", self.decide('gh pr merge "$(gh pr view --json number)"')[1])
        self.view([{"conclusion": "SUCCESS"}])
        self.passed("L2")
        self.assertEqual("ask", self.decide("gh pr merge 3 --squash")[0])
        self.assertEqual("ask", self.decide("gh pr ready 3")[0])

    def test_a_commit_runs_the_configured_checks(self) -> None:
        self.write(
            {"commit": "lint Owner/* *.txt grep -L bad $FILES | grep . && ! grep -n bad $FILES\n"}, self.settings
        )
        self.write({"app.txt": "bad\n"})
        self.assertRegex(str(self.decide("git commit -am x")), "deny.*bad")
        self.write({"app.txt": "fine\n"})
        self.assertEqual("pass", self.decide("git commit -am x")[0])

    def test_only_the_committed_files_are_checked(self) -> None:
        self.write({"a.ts": "const a = 1; // b\n", "b.ts": "const b = 1;\n", "app.txt": "two\n"})

        self.write({"sub/c.ts": "const a = 1; // b\n"})

        for command in ("git commit -am x", "git add b.ts && git commit -m x", "git commit --allow-empty -m x"):
            self.assertEqual("pass", self.decide(command)[0])

        for command in (
            "git add -A && git commit -m x",
            "git commit -m x a.ts",
            "cd sub && git add c.ts && git commit -m x",
            'cd "$(git rev-parse --show-toplevel)" && git add a.ts && git commit -m x',
        ):
            self.assertEqual("deny", self.decide(command)[0])

    def test_a_first_commit_passes(self) -> None:
        self.git("init", "-q", str(self.folder / "new"))

        self.assertEqual("pass", self.decide(f"cd {self.folder}/new && git commit --allow-empty -m first")[0])
        self.assertEqual("pass", self.decide("cd - && git commit --allow-empty -m first")[0])

    def test_a_kept_finding_passes(self) -> None:
        self.write({"a.ts": "const a = 1; // b\n"})
        self.git("add", "-A")
        finding = self.decide("git commit -m x")[1].splitlines()[1].split()[0]
        self.write({"agents-kept": f"{finding} the licence\n"}, self.repo / ".git")
        self.assertEqual("pass", self.decide("git commit -m x")[0])
