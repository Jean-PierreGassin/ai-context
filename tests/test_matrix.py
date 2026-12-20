import json
import pathlib
import subprocess

from support import TOOLS, ToolTest


class MatrixTest(ToolTest):
    """Phase 6: how the checks behave across the kinds of repository I work in."""

    def project(self, name: str, remote: str, files: dict[str, str]) -> pathlib.Path:
        folder = self.home / "workspace" / name
        self.write(files, folder)
        self.git("init", "-q", "-b", "main", str(folder), at=self.folder)
        self.git("remote", "add", "origin", f"https://github.com/{remote}.git", at=folder)
        self.git("add", "-A", at=folder)
        self.git("commit", "-q", "-m", "start", at=folder)

        return folder

    def eng(self, folder: pathlib.Path, *arguments: str) -> subprocess.CompletedProcess[str]:
        command = ["python3", "-B", str(TOOLS / "eng.py"), *arguments]

        return subprocess.run(command, cwd=folder, env=self.environment, capture_output=True, text=True, check=False)

    def test_no_tooling_in_my_repositories_blocks_and_elsewhere_only_reports(self) -> None:
        for remote, wanted in (("jean-pierregassin/mine", 1), ("tixelrocks/web", 1), ("someone/else", 0)):
            folder = self.project(remote.replace("/", "-"), remote, {"a.ts": "export const a = 1\n"})
            self.write({"new.ts": "const c = 1; // new\n"}, folder)
            done = self.eng(folder, "check")
            self.assertEqual(wanted, done.returncode, remote)
            self.assertIn("comment" if wanted else "(observe)", done.stderr, remote)

    def test_missing_project_dependencies_skip_with_their_reason(self) -> None:
        php = {"composer.json": '{"require": {"php": "^8.1"}}', "phpstan.neon": "", "a.php": "<?php\n"}
        folder = self.project("old", "tixelrocks/old", {**php, "eslint.config.js": "", "a.ts": ""})
        self.write({"a.php": "<?php\n\n$a = 1;\n", "a.ts": "export const k = 1\n"}, folder)
        done = self.eng(folder, "check")
        self.assertEqual((0, ""), (done.returncode, done.stderr))
        php = ["python3", "-B", str(TOOLS / "php_lint.py"), "phpstan", "a.php"]
        skipped = subprocess.run(php, cwd=folder, env=self.environment, capture_output=True, text=True, check=False)
        self.assertEqual(0, skipped.returncode)
        self.assertIn("vendor/ is missing", skipped.stderr)

    def test_the_project_formatter_owns_layout_where_mine_would_disagree(self) -> None:
        self.write({"commit": "format * *.php sed -i 's/array()/[]/' $FILES\n"}, self.settings)
        mine = self.project("mine", "jean-pierregassin/mine", {"a.php": ""})
        theirs = self.project("theirs", "tixelrocks/theirs", {"a.php": "", ".php-cs-fixer.dist.php": "<?php\n"})

        for folder in (mine, theirs):
            self.write({"a.php": "<?php\n$a = array();\n"}, folder)
            self.eng(folder, "fix")

        self.assertEqual("<?php\n$a = [];\n", (mine / "a.php").read_text())
        self.assertEqual("<?php\n$a = array();\n", (theirs / "a.php").read_text())
        self.assertIn("the project owns layout", self.eng(theirs, "explain").stdout)

    def test_a_turn_checks_every_repository_in_a_multi_repository_workspace(self) -> None:
        first = self.project("web", "tixelrocks/web", {"a.ts": "export const a = 1\n"})
        second = self.project("repos/ui", "tixelrocks/ui", {"b.ts": "export const b = 1\n"})
        self.write({"new.ts": "const c = 1; // new\n"}, second)
        event = json.dumps({"cwd": str(first)})
        done = subprocess.run(
            ["python3", "-B", str(TOOLS / "harness.py"), "claude", "turn"],
            cwd=first,
            env=self.environment,
            input=event,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual("block", json.loads(done.stdout)["decision"])
        self.assertIn("new.ts", json.loads(done.stdout)["reason"])

    def test_a_repository_can_opt_out_of_one_tool_or_everything(self) -> None:
        folder = self.project("mine", "jean-pierregassin/mine", {"a.ts": "export const a = 1\n"})
        self.write({"new.ts": "const c = 1; // new\n"}, folder)
        policy = '[repos."jean-pierregassin/mine"]\noff = ["house-rules"]\n'
        self.write({"policy.toml": policy}, self.settings)
        self.assertEqual(0, self.eng(folder, "check").returncode)
        self.write({"policy.toml": '[repos."jean-pierregassin/*"]\nmode = "observe"\n'}, self.settings)
        self.assertIn("(observe)", self.eng(folder, "check").stderr)
