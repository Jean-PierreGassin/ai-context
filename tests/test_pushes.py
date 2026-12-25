import re

from support import GuardCase


class PushTest(GuardCase):
    def setUp(self) -> None:
        super().setUp()
        thing = self.home / "code" / "thing"
        thing.parent.mkdir()
        self.git("branch", "trunk", "main")
        self.git("clone", "-q", "-b", "trunk", str(self.repo), str(thing))
        self.git("remote", "set-head", "origin", "trunk", at=thing)
        self.git("tag", "v1.2.3")

    def test_a_push_asks_when_it_reaches_trunk_or_forces(self) -> None:
        pushes = {
            ("ask", "trunk"): r"""
        git push origin main  git push origin HEAD:main  git push origin HEAD:refs/heads/main  git push origin master
        git push origin "$(git rev-parse HEAD):main"  git push --delete origin main  git push origin :main
        git push --all origin  git push --branches  git push origin 'refs/heads/*:refs/heads/*'
        git switch main && git push  git switch main && git push origin @  git switch main && git push -o ci.skip origin
        git switch main && git merge feature && git push  git switch main && git checkout -- app.txt && git push
        git switch main && git push origin "$(git branch --show-current)"  git switch main && git push --follow-tags
        cd ~/code/thing && git push  git switch -c fix && cd ~/code/thing && git push  git -C ~/code/thing push origin trunk  bash -c 'git push origin main'
        for b in main develop; do git push origin feature:$b; done
        git push origin HEAD:heads/main  git switch main && git push upstream  git switch main && git push ../fork
        python3 ~/.agents/tools/pane.py run push -- git push origin main
        """,
            ("ask", "force"): r"""
        git push --force  git push -f origin feature  git push -uf origin feature  git push --force-with-lease
        git push --force-with-lease=feature:abc origin feature  git push origin +feature  git push --mirror
        git push --force origin HEAD:main  git push origin +HEAD:main  gh stack push  gh stack sync
        """,
            ("pass", ""): r"""
        git push  git push -u origin feature  git push origin feature 2>/dev/null # keep main  git push origin HEAD
        git push -u origin "$(git branch --show-current)"  git switch -c fix main && git push -u origin HEAD
        git switch main && cd ~/code/thing && git switch -c fix && git push  git push origin main:feature
        for b in one two; do git push origin $b; done
        git fetch origin main; for b in one two; do git push origin $b; done
        for b in $(git branch --merged main); do git push origin --delete $b; done
        git push --tags  git switch main && git push --tags  git push origin v1.2.3  git push origin HEAD:refs/tags/v2
        git tag v5 && git push origin v5  git push origin --delete feature  git push origin feature/main
        git push --dry-run origin main  git push -n --force  git push -o force origin feature  git push -ofast origin feature
        git push --no-force origin feature  git fetch origin main  git stash push main  gh stack view
        """,
        }

        for (wanted, reason), commands in pushes.items():
            for command in re.split(r"\s{2,}|\n", commands.strip()):
                with self.subTest(command):
                    decision, why = self.decide(command)
                    self.assertEqual(wanted, decision)
                    self.assertIn(reason, why)

    def test_a_branch_that_tracks_trunk_asks_when_a_plain_push_lands_there(self) -> None:
        self.git("branch", "-u", "origin/main")
        self.expect("pass", "git push")
        self.git("config", "push.default", "upstream")
        self.expect("ask", "git push")

    def test_a_plain_push_asks_when_trunk_is_on_a_remote_with_another_name(self) -> None:
        self.git("remote", "rename", "origin", "upstream")
        self.git("switch", "-q", "main")
        self.expect("ask", "git push", "git push origin", "git push upstream")

    def test_a_target_the_guard_cannot_read_is_not_taken_for_the_branch_checked_out(self) -> None:
        self.git("switch", "-q", "main")
        self.expect(
            "pass", "for b in one two; do git push origin --delete $b; done", 'git push origin "$(cat tag.txt)"'
        )
        self.expect(
            "ask", 'git push origin "$(git branch --show-current)"', "git push origin $(git branch --show-current)"
        )
        self.expect("ask", 'git push origin "$(git symbolic-ref --short HEAD)"')
        self.expect("ask", 'git push origin "$(git -C . branch --show-current 2>/dev/null)"')
        self.expect("ask", 'B=$(git rev-parse --abbrev-ref HEAD); git push origin "$B"')

    def test_a_full_send_repository_pushes_to_trunk_but_still_asks_before_a_force_push(self) -> None:
        self.git("remote", "add", "fork", "https://github.com/other/thing.git")
        self.write({"full-send": "Owner/Thing\n"}, self.settings)
        self.expect("pass", "git push origin main", "git push origin HEAD:main", "git switch main && git push")
        self.expect("ask", "git push fork main", "git push --force origin main", "git push origin +HEAD:main")
        self.git("switch", "-q", "main")
        self.git("config", "branch.main.pushRemote", "fork")
        self.expect("ask", "git push")
        self.expect("pass", "git push origin")
        self.git("switch", "-q", "feature")
        self.expect("ask", "git switch main && git push")
        self.write({"full-send": "owner/other\n"}, self.settings)
        self.expect("ask", "git push origin main")

    def test_every_agent_stops_at_a_push_to_trunk(self) -> None:
        for agent, wanted in (("amp", "ask"), ("codex", "deny")):
            for command in ("git push origin main", "git push -f"):
                self.assertEqual(wanted, self.decide(command, agent)[0], f"{agent}: {command}")
