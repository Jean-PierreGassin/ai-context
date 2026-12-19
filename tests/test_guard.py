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
HUSKY=0 python3 ~/.agents/tools/pane.py run commit -- git commit -m x  HUSKY=0 bash -c 'git commit -m x'
export SKIP=x; rex run -- git commit -m x  rex run --env HUSKY=0 -- git commit -m x
rex run --env=HUSKY=0 -- git commit -m x  LEFTHOOK=0 op run -- sh -c 'git commit -m x'
""",
    "ask": r"""
gh repo delete a/b --yes  gh api -X DELETE repos/a/b
gh pr comment 3 -b '@alice review'
gh pr merge 3  gh pr -R a/b merge 3  gh pr create --title x --body y  gh pr close 3 --comment hello
gh api -XPUT repos/a/b/pulls/3/merge  gh api repos/a/b/issues/3/comments -fbody=hello  gh pr ready 3
gh pr edit 3 --add-reviewer=alice
gh repo create a/b --public --source . --push
gh api repos/a/b/pulls -f title=x -f head=feature -f base=main
gh api -iXPUT repos/a/b/pulls/3/merge
gh api graphql -f query='mutation { addPullRequestReviewThreadReply(input: {}) { id } }'
gh pr comment 3 -b hello
gh pr review 3 --approve  gh release create v1  gh workflow run deploy.yml
gh api -X POST repos/a/b/issues/3/comments -f body=hello  npm publish
rex run --wait -- npm publish  op run --env-file=x -- sh -c 'npm publish'
python3 ~/.agents/tools/pane.py run publish -- npm publish
python3 ~/.agents/tools/record.py /tmp/evidence -- npm publish
""",
    "pass": r"""
git push -u origin feature  git push origin feature 2>/dev/null # keep main
git push origin main  git switch main && git push origin @  git switch main && git push -o ci.skip origin
git push origin HEAD:main  git switch main && git merge feature && git push  git push --all origin
git switch main && git checkout -- app.txt && git push  git switch -c fix && cd ~/code/thing && git push
git push origin "$(git rev-parse HEAD):main"  git switch main && git push origin "$(git branch --show-current)"
git push --force origin HEAD:master
git push --force-with-lease  git push origin +feature  git push --tags  git push origin v1.2.3
git tag v5 && git push origin v5  git push origin HEAD:refs/tags/v2
git push -u origin "$(git branch --show-current)"
gh api graphql -f query='mutation { resolveReviewThread(input: {}) { id } }'
git switch -c fix main && git push -u origin HEAD
gh pr create --draft --title x --body 'Explains `git push --force` and $(rm -rf ~)'
gh pr create --draft --title x --body "Explains \`rm -rf ~\`"  git config core.hooksPath .githooks
git config --get core.hooksPath  gh pr close 3  git status
git commit -m 'explain --no-verify' --allow-empty  echo 'git push --force'
gh pr comment 3 -b '@reviewbot review'  gh api repos/a/b/pulls/3/comments  grep -rn no-verify .
cat .env.example .env.local.example  ls -la .env  cp .env.example .env
jq .env.PORT package.json  grep -n .env .gitignore
cat .env  head -3 app/.env.local  grep KEY .env*  op run -- cat .env
python3 ~/.agents/tools/record.py /tmp/evidence -- cat .env
[ -n "$TX_DB_PASSWORD" ] && echo has-password; grep -c TX_DB_PASSWORD .env
rm -rf node_modules dist  rm -rf ~/code/thing/build  D=$(mktemp -d); rm -rf "$D/copy"
python3 ~/.agents/tools/pane.py run tests -- make test  python3 ~/.agents/tools/record.py /tmp/evidence -- make test  rex split -b x -- make test
rex run -- git commit -m x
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
        self.view("SUCCESS")

    def view(self, *states: str, body: str = "") -> None:
        checks = [{"conclusion": state} for state in states]
        answer = json.dumps({"headRefOid": self.head, "statusCheckRollup": checks, "body": body})
        people = "*users/reviewbot*) echo Organization;; *users/*) echo User;;"
        self.program("gh", f"case \"$*\" in {people} 'pr view 3 '*) echo '{answer}';; esac")

    def passed(self, level: str) -> None:
        record = json.dumps({"commit": self.head, "verdict": "pass", "level": level})
        self.write({f"final-check/{level}.json": record}, self.state)

    def test_decisions(self) -> None:
        self.passed("L2")

        for wanted, commands in DECISIONS.items():
            self.expect(wanted, *re.split(r"\s{2,}|\n", commands.strip()))

        self.expect(
            "pass",
            f"git commit --allow-empty -m '/{'long' * 80}/'",
            "gh pr create --draft --title x --body \"$(cat <<'EOF'\ngit push --force origin main\nrm -rf ~\nEOF\n)\"",
        )

    def test_a_session_deletes_only_repositories_it_made(self) -> None:
        def decision(command: str, session: str = "one") -> str:
            return self.decide(command, session=session, cwd=f"{self.home}/code")[0]

        for command in (f"git clone -q {self.repo} mine", "git init made", "git init thing"):
            self.assertEqual("pass", decision(command))
            self.git(*command.split()[1:], at=self.home / "code")

        self.assertEqual("ask", decision(f"git clone {self.repo} asked && npm publish"))
        self.git("clone", "-q", str(self.repo), "asked", at=self.home / "code")
        self.write({".amp/in/x/.git/HEAD": ""}, self.home)

        for command in ("rm -rf mine", "rm -rf made/", "rm -rf ~/.amp/in/x"):
            self.assertEqual("pass", decision(command), command)

        for command in ("rm -rf thing", "rm -rf asked", "rm -rf ~"):
            self.assertEqual("deny", decision(command), command)

        self.assertEqual("deny", decision("rm -rf mine", "two"))

    def test_a_connector_cannot_open_a_pull_request(self) -> None:
        event = '{"tool_name": "mcp__codex_apps__github__create_pull_request"}'

        self.prints('"deny"', "guard", "codex", text=event)

    def test_codex_hands_the_command_over(self) -> None:
        self.assertRegex(str(self.decide("npm publish", "codex")), "deny.*Give the user the exact command")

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
        self.expect("pass", "gh api repos/a/b/pulls")
        self.passed("L1")
        self.assertNotIn("final_check", str([self.decide(command) for command in opening.split("\n")]))
        self.expect("pass", "glab mr create --draft")
        opens = "gh pr create --draft"
        self.expect("deny", f"git commit --allow-empty -m x && {opens}", f"git switch main && {opens}")

    def test_a_merge_needs_green_checks_and_a_final_check(self) -> None:
        self.explain("no passing final check, and its checks are green", "gh pr merge 3")
        self.write({"merge-allowed": "Owner/Thing\n"}, self.settings)
        self.explain("no passing final check", "gh pr merge 3 --squash")
        self.passed("L1")
        self.expect("pass", "gh pr merge 3 --squash")
        self.view("SUCCESS", body="- [x] Run it")
        self.expect("pass", "gh pr merge 3 --squash", "gh pr ready 3")

        for mark in ("-", "*", "+", "1.", "2)", "> -"):
            self.view("SUCCESS", body=f"{mark} [ ] Run it")
            self.explain("open checkboxes", "gh pr merge 3 --squash")

        self.explain("open checkboxes", "gh pr ready 3")
        self.view("FAILURE")
        self.explain("not green", "gh pr merge 3 --squash")
        self.view()
        self.expect("pass", "gh pr merge 3 >/dev/null")
        self.passed("L3")
        self.expect("ask", "gh pr merge 3")

        for path in (".circleci/config.yml", ".github/workflows/check.yml"):
            self.commit({path: "on: push\n", "sub/a.txt": path})
            self.head = self.git("rev-parse", "HEAD")
            self.git("rm", "-q", path)
            self.view()
            self.passed("L1")
            self.explain("checks do not exist", "cd sub && gh pr merge 3")

        self.head = "1" * 40
        self.view()
        self.passed("L1")
        self.explain("checks do not exist", "gh pr merge 3")
        self.explain("by its number", 'gh pr merge "$(gh pr view --json number)"')
        self.view("SUCCESS")
        self.passed("L2")
        self.expect("ask", "gh pr merge 3 --squash", "gh pr ready 3")
