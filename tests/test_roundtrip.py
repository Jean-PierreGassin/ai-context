import os
from unittest import mock

import checks
import policy
import roundtrip
from support import ToolTest


class RoundTripTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.commit({"web/a.ts": "export const a = 1\n", "web/.prettierrc": "{}\n"})
        self.write({"web/a.ts": "export const a = 1\nexport const b = 2\n"})
        self.mine = ["perl -pi -e s/const/let/ $FILES"]
        patched = mock.patch.dict(os.environ, self.environment)
        patched.start()
        self.addCleanup(patched.stop)

    def prettier(self, body: str) -> None:
        path = self.repo / "web/node_modules/.bin/prettier"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def verdict(self) -> str:
        return roundtrip.verdict(self.repo, "web/a.ts", self.mine, {2})

    def test_the_project_formatter_decides_whether_the_two_agree(self) -> None:
        self.assertIn("could not run here", self.verdict())
        self.prettier("sed s/let/const/")
        self.assertIn("web/a.ts:2, and the project's formatter undoes it", self.verdict())
        self.prettier("cat")
        self.assertIn("the project's formatter keeps it, so they agree", self.verdict())
        self.assertEqual("export const a = 1\nexport const b = 2\n", (self.repo / "web/a.ts").read_text())

    def test_a_project_rule_that_contradicts_mine_wins_without_blocking(self) -> None:
        found = [("eslint", "eslint\nweb/a.ts:2: curly Expected { after 'if' condition. (yours)\nweb/a.ts:2: no-var x")]
        self.assertEqual(found, checks.settle(str(self.repo), found))
        self.write({"web/eslint.config.js": "export default [{ rules: { curly: ['error', 'multi'] } }]\n"})
        settled = checks.settle(str(self.repo), found)
        self.assertEqual(("eslint", "eslint\nweb/a.ts:2: no-var x"), settled[0])
        self.assertIn("the project's curly: multi contradicts it", settled[1][1])
        self.write({"policy.toml": '[repos."*"]\nmode = "enforce"\n'}, self.settings)

        with mock.patch.object(policy, "SETTINGS", self.settings):
            self.assertEqual(["eslint\nweb/a.ts:2: no-var x"], checks.blocking(str(self.repo), settled))
