import json

import php_lint
from support import ToolTest


class PhpLintTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("php", "true")
        self.environment["XDG_CACHE_HOME"] = str(self.folder / "cache")

    def fake(self, tool: str) -> None:
        script = f'echo "$@" > {self.folder}/{tool}-args.txt\n'
        script += f'while [ $# -gt 1 ] && [ "$1" != "-c" ] && [ "$1" != "--config" ]; do shift; done; [ $# -lt 2 ] || cat "$2" > {self.folder}/{tool}.txt'
        self.write({f"vendor/bin/{tool}": f"#!/bin/sh\n{script}\n"})
        (self.repo / "vendor/bin" / tool).chmod(0o755)

    def lint(self, tool: str, *files: str) -> str:
        done = self.tool("php_lint", tool, *files)
        self.assertEqual(0, done.returncode, done.stderr)

        return done.stderr

    def test_only_the_project_config_is_used(self) -> None:
        project = {"preset": "psr12", "rules": {"concat_space": {"spacing": "none"}}, "notPath": ["old/"]}
        self.write({"pint.json": json.dumps(project), "a.php": "", "old/b.php": ""})
        self.fake("pint")
        self.lint("pint", "a.php", "old/b.php")
        self.assertEqual(project, json.loads((self.folder / "pint.txt").read_text()))
        self.assertTrue((self.folder / "pint-args.txt").read_text().strip().endswith(" a.php"))

    def test_without_a_config_nothing_is_added(self) -> None:
        self.fake("pint")
        self.assertIn("pint skipped, the project has no config for it", self.lint("pint", "a.php"))
        self.assertFalse((self.folder / "pint-args.txt").exists())

        self.write({"composer.json": '{"require-dev": {"laravel/pint": "^1"}}'})
        self.lint("pint", "a.php")
        self.assertEqual("a.php", (self.folder / "pint-args.txt").read_text().strip())

    def test_an_excluded_file_alone_runs_nothing(self) -> None:
        self.write({"pint.json": json.dumps({"exclude": ["legacy"]}), "legacy/a.php": ""})
        self.fake("pint")
        self.lint("pint", "legacy/a.php")
        self.assertFalse((self.folder / "pint-args.txt").exists())

    def test_rector_and_phpstan_need_the_project_vendor(self) -> None:
        self.write({"phpstan-baselined.neon": "", "phpstan.neon": "", "rector.php": "<?php\n"})
        self.fake("phpstan")
        self.assertIn("phpstan skipped, it needs the project's vendor/", self.lint("phpstan", "a.php"))
        self.assertFalse((self.folder / "phpstan.txt").exists())

        self.write({"vendor/autoload.php": "<?php\n"})
        self.fake("rector")
        self.lint("phpstan", "a.php")
        self.lint("rector", "a.php")
        includes = (self.folder / "phpstan.txt").read_text().splitlines()
        self.assertEqual(["includes:", f"    - {self.repo}/phpstan-baselined.neon"], includes)
        self.assertIn(f"(require '{self.repo}/rector.php')($config);", (self.folder / "rector.txt").read_text())
        self.assertIn(f"--config {self.folder}/cache/ai-context/php/", (self.folder / "rector-args.txt").read_text())

    def test_orb_setup_adds_its_checks_once_and_skips_what_is_installed(self) -> None:
        self.write({"commit": "lint * *.ts npx eslint $FILES\n"}, self.settings)
        self.program("composer", f"echo composer >> {self.folder}/installed.txt")
        self.program("sudo", f"echo sudo >> {self.folder}/installed.txt")
        self.tool("orb")
        self.write({".config/composer/vendor/bin/rector": ""}, self.home)
        self.tool("orb")
        lines = (self.settings / "commit").read_text().splitlines()
        self.assertEqual(
            ["lint * *.ts npx eslint $FILES", "format * *.php python3 ~/.agents/tools/php_lint.py pint $FILES"],
            lines[:2],
        )
        self.assertEqual(4, len(lines))
        self.assertEqual("composer", (self.folder / "installed.txt").read_text().strip())

    def test_the_project_wins_where_user_rules_conflict(self) -> None:
        self.assertEqual(
            {"preset": "laravel", "rules": {"a": True, "b": {"x": 1, "y": 2}}, "exclude": ["old"]},
            php_lint.layered(
                {"preset": "laravel", "rules": {"a": True, "b": {"x": 1, "y": 1}}},
                {"rules": {"b": {"y": 2}}, "exclude": ["old"]},
            ),
        )
