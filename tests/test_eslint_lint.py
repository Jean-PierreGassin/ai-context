import json

from support import ToolTest


class EslintLintTest(ToolTest):
    def fake_eslint(self, folder: str = "") -> None:
        path = self.repo / folder / "node_modules/.bin/eslint"
        found = [{"line": line, "ruleId": "no-var", "message": "Unexpected var."} for line in (1, 2)]
        output = json.dumps([{"filePath": str(self.repo / folder / "src/a.ts"), "messages": found}])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\necho \"$@\" >> {self.folder}/args.txt\necho '{output}'\nexit 1\n")
        path.chmod(0o755)

    def test_the_project_eslint_reports_only_added_lines(self) -> None:
        self.commit({"web/src/a.ts": "var a = 1\n", "web/eslint.config.js": "export default []\n"})
        self.write({"web/src/a.ts": "var a = 1\nvar b = 2\n"})
        self.fake_eslint("web")
        done = self.tool("eslint_lint", "web/src/a.ts")
        self.assertEqual((1, ["web/src/a.ts:2: no-var Unexpected var."]), (done.returncode, done.stdout.splitlines()))
        self.assertIn("--format json", (self.folder / "args.txt").read_text())

    def test_without_an_installed_eslint_or_its_config_it_skips_with_the_reason(self) -> None:
        self.write({"src/a.ts": "var a = 1\n"})
        done = self.tool("eslint_lint", "src/a.ts")
        self.assertEqual((0, ""), (done.returncode, done.stdout))
        self.assertIn("no installed eslint with a config", done.stderr)
        self.fake_eslint()
        self.assertEqual(0, self.tool("eslint_lint", "src/a.ts").returncode)
