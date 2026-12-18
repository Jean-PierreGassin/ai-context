import json

from support import ToolTest


class PhpLintTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("php", "true")
        self.environment["XDG_CACHE_HOME"] = str(self.folder / "cache")

    def fake(self, tool: str) -> None:
        script = f'echo "$@" > {self.folder}/{tool}-args.txt\n'
        script += (
            f'while [ "$1" != "-c" ] && [ "$1" != "--config" ]; do shift; done; cat "$2" > {self.folder}/{tool}.txt'
        )
        self.write({f"vendor/bin/{tool}": f"#!/bin/sh\n{script}\n"})
        (self.repo / "vendor/bin" / tool).chmod(0o755)

    def lint(self, tool: str, *files: str) -> str:
        done = self.tool("php_lint", tool, *files)
        self.assertEqual(0, done.returncode, done.stderr)

        return done.stderr

    def test_the_project_config_wins_over_the_user_one(self) -> None:
        project = {"preset": "psr12", "rules": {"concat_space": {"spacing": "none"}}, "notPath": ["old/"]}
        self.write({"pint.json": json.dumps(project), "a.php": "", "old/b.php": ""})
        self.fake("pint")
        self.lint("pint", "a.php", "old/b.php")
        merged = json.loads((self.folder / "pint.txt").read_text())
        self.assertEqual(project | {"rules": {"concat_space": {"spacing": "none"}}}, merged)
        self.assertTrue((self.folder / "pint-args.txt").read_text().strip().endswith(" a.php"))

        self.write({"pint.json": json.dumps({"rules": {"concat_space": {"spacing": "one"}}})})
        self.lint("pint", "a.php")
        self.assertEqual("laravel", json.loads((self.folder / "pint.txt").read_text())["preset"])

    def test_an_excluded_file_alone_runs_nothing(self) -> None:
        self.write({"pint.json": json.dumps({"exclude": ["legacy"]}), "legacy/a.php": ""})
        self.fake("pint")
        self.lint("pint", "legacy/a.php")
        self.assertFalse((self.folder / "pint-args.txt").exists())

    def test_rector_and_phpstan_need_the_project_vendor(self) -> None:
        self.fake("phpstan")
        self.assertIn("phpstan skipped, it needs the project's vendor/", self.lint("phpstan", "a.php"))
        self.assertFalse((self.folder / "phpstan.txt").exists())

        self.write({"vendor/autoload.php": "<?php\n", "phpstan.neon": "", "rector.php": "<?php\n"})
        self.fake("rector")
        self.lint("phpstan", "a.php")
        self.lint("rector", "a.php")
        includes = (self.folder / "phpstan.txt").read_text().splitlines()
        self.assertEqual(["user-phpstan.neon", "phpstan.neon"], [line.rpartition("/")[2] for line in includes[1:]])
        layers = (self.folder / "rector.txt").read_text()
        self.assertLess(layers.index("user-rector.php"), layers.index(f"{self.repo}/rector.php"))
        self.assertIn(f"--config {self.folder}/cache/ai-context/php/", (self.folder / "rector-args.txt").read_text())
