import json
import shutil
import subprocess
import unittest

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
        project, mine = "web/src/a.ts:2: no-var Unexpected var.", "web/src/a.ts:2: no-var Unexpected var. (yours)"
        self.assertEqual((1, [project, mine]), (done.returncode, done.stdout.splitlines()))
        self.assertIn("--format json", (self.folder / "args.txt").read_text())

    def test_without_an_installed_eslint_or_its_config_it_skips_with_the_reason(self) -> None:
        self.write({"src/a.ts": "var a = 1\n"})
        done = self.tool("eslint_lint", "src/a.ts")
        self.assertEqual((0, ""), (done.returncode, done.stdout))
        self.assertIn("no installed eslint with a config", done.stderr)
        self.fake_eslint()
        self.assertEqual(0, self.tool("eslint_lint", "src/a.ts").returncode)

    def program_output(self, *command: str) -> str:
        return subprocess.run(command, cwd=self.repo, capture_output=True, text=True, check=True).stdout

    @unittest.skipUnless(shutil.which("node"), "needs node to load the generated config")
    def test_my_rules_run_beside_the_project_config_except_those_it_turns_off(self) -> None:
        self.commit({"src/a.ts": "var a = 1\n", "eslint.config.js": "export default []\n"})
        self.write({"src/a.ts": "var a = 1\nvar b = 2\n"})
        self.fake_eslint()
        done = self.tool("eslint_lint", "src/a.ts")
        self.assertIn("src/a.ts:2: no-var Unexpected var. (yours)", done.stdout.splitlines())
        calls = sorted((self.folder / "args.txt").read_text().splitlines(), key=lambda call: "--config" in call)
        self.assertEqual((2, False), (len(calls), "--config" in calls[0]))
        mine = calls[1].split()[calls[1].split().index("--config") + 1]
        project = {"plugins": {"vue": {}}, "rules": {"curly": "off", "no-nested-ternary": [0]}, "files": ["**/*.vue"]}
        self.write(
            {"eslint.config.js": f"export default [{json.dumps(project)}]\n", "package.json": '{"type": "module"}'}
        )
        loaded = json.loads(
            self.program_output(
                "node", "--input-type=module", "-e", f"console.log(JSON.stringify((await import('{mine}')).default))"
            )
        )
        self.assertEqual({"plugins": {"vue": {}}, "files": ["**/*.vue"]}, loaded[0])
        self.assertNotIn("curly", loaded[-1]["rules"])
        self.assertNotIn("no-nested-ternary", loaded[-1]["rules"])
        self.assertIn("vue/require-v-for-key", loaded[-1]["rules"])
        self.assertNotIn("@typescript-eslint/no-explicit-any", loaded[-1]["rules"])

    def test_an_eslint_that_crashes_says_so_instead_of_passing(self) -> None:
        self.commit({"src/a.ts": "var a = 1\n", "eslint.config.js": "export default []\n"})
        self.write({"src/a.ts": "var a = 1\nvar b = 2\n"})
        crash = "echo 'Oops! Something went wrong!' >&2; echo \"Cannot find module '/x/.nuxt/eslint.config.mjs'\" >&2; exit 2"
        self.write({"node_modules/.bin/eslint": f"#!/bin/sh\n{crash}\n"})
        (self.repo / "node_modules/.bin/eslint").chmod(0o755)
        done = self.tool("eslint_lint", "src/a.ts")
        self.assertEqual(0, done.returncode)
        self.assertIn("eslint_lint: skipped, eslint failed (run nuxi prepare to generate .nuxt): Oops!", done.stderr)
