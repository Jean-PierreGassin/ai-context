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
gh pr create -d -a @me --title x --body 'L1 (you check the result): the guidance rule covers it'
gh pr edit 3 --body 'final check passed on 3875dd2e50fe'
gh pr create -d -a @me --title x --body 'final check: review needed'
gh pr create --draft --title x --body y  gh pr create -d --title x --body y --reviewer @me
""",
    "ask": r"""
gh pr merge 3  gh pr -R a/b merge 3  gh pr ready 3
gh repo delete a/b --yes  gh api -X DELETE repos/a/b
gh pr comment 3 -b '@alice review'
gh pr create -a @me --title x --body y  gh pr close 3 --comment hello
gh api -XPUT repos/a/b/pulls/3/merge  gh api repos/a/b/issues/3/comments -fbody=hello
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
gh pr create -d -a @me --title x --body 'Explains `git push --force` and $(rm -rf ~)'
gh pr create -d -a @me --title x --body 'Adds an L2 cache and a final check before saving, and moves the guard clause up'
gh pr create -d -a @me --title 'Keep risk levels out of PR bodies' --body 'The guard refuses gh pr create when the body names a risk level'
gh pr create -d -a @me --title x --body 'Before: final check: passes with an empty evidence folder'
gh pr create -d -a @me --title 'Cap review rounds at three' --body 'Before: the guard asked once the final check passed, when it is L2 (you read the diff) or above'
gh pr create -d -a @me --title 'Loads the L1 config' --body 'Lowers regression risk' && python3 ~/.agents/tools/risk.py
gh pr create -d -a @me --title x --body "Explains \`rm -rf ~\`"  git config core.hooksPath .githooks
git config --get core.hooksPath  gh pr close 3  git status
gh pr create -d -a@me --title x --body y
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
        record = json.dumps({"commit": self.head, "verdict": "pass", "level": level, "reason": "a test"})
        self.write({"final-check/head.json": record}, self.state)

    def test_decisions(self) -> None:
        self.passed("L2")

        for wanted, commands in DECISIONS.items():
            self.expect(wanted, *re.split(r"\s{2,}|\n", commands.strip()))

        self.expect(
            "pass",
            f"git commit --allow-empty -m '/{'long' * 80}/'",
            "gh pr create -d -a @me --title x --body \"$(cat <<'EOF'\ngit push --force origin main\nrm -rf ~\nEOF\n)\"",
        )
        self.expect(
            "deny",
            "gh pr create -d -a @me --title x --body \"$(cat <<'EOF'\nfinal check passed on 3875dd2e50fe\nEOF\n)\"",
            "gh pr create -d -a @me --title x --body-file - <<'EOF'\nL2 (you read the diff): no rule covers it\nEOF",
            "gh pr create -d -a @me --title x --body \"Intro $(cat <<'EOF'\nfinal check: stopped\nEOF\n)\"",
        )
        self.write({"body.md": "final check passed on 3875dd2e50fe\n", "tests/output.txt": "final check: pass\n"})
        self.expect(
            "deny",
            "gh pr create -d -a @me --title 'L2 (you read the diff): no rule covers it' --body x",
            "gh pr new -a @me --title x --body-file body.md",
            'gh pr create -d -a @me --title x --body "$(cat body.md)"',
        )
        self.expect(
            "pass",
            "gh pr create -d -a @me --title x --body 'Adds notes' && cat <<'EOF'\nL1 (you check the result): docs\nEOF",
            "gh pr create -d -a @me --title x --body \"$(cat <<'EOF'\nCovered by tests/output.txt\nEOF\n)\"",
        )

    def test_a_connector_cannot_open_a_pull_request(self) -> None:
        self.prints('"deny"', "guard", "codex", text='{"tool_name": "mcp__codex_apps__github__create_pull_request"}')

    def test_codex_hands_the_command_over(self) -> None:
        self.assertRegex(str(self.decide("npm publish", "codex")), "deny.*Give the user the exact command")

    def test_no_pull_request_before_a_pass(self) -> None:
        opening = """gh pr create -d -a @me --title x --body y
gh pr new -d -a @me -H me:feature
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
        opens = "gh pr create -d -a @me"
        self.expect("deny", f"git commit --allow-empty -m x && {opens}", f"git switch main && {opens}")

    def test_a_script_that_skips_hooks_is_refused(self) -> None:
        self.write({"replay.sh": "#!/bin/sh\ngit cherry-pick x\ngit commit --no-verify -m x\n"})
        self.write({"tidy.sh": "#!/bin/sh\ngit commit -m x\n", "go.py": 'run(["git", "commit", "--no-verify"])\n'})
        (self.repo / "replay.sh").chmod(0o755)

        for command in ("bash replay.sh", "./replay.sh", "python3 go.py"):
            self.assertEqual("deny", self.decide(command)[0], command)

        self.assertNotEqual("deny", self.decide("sh tidy.sh")[0])
        self.expect("pass", f"python3 -c 'print({'1+' * 200}1)'")
