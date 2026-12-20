import json
import shutil

import php_lint
from support import ToolTest

LISTED = """case "$*" in *--test*) printf '%s' '{"files": [{"path": "a.php"}]}'; exit 1;; esac\n"""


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
        self.assertTrue((self.folder / "pint-args.txt").read_text().strip().endswith(" --test --format=json a.php"))

    def test_without_a_config_nothing_is_added(self) -> None:
        self.fake("pint")
        self.assertIn("pint skipped, the project has no config for it", self.lint("pint", "a.php"))
        self.assertFalse((self.folder / "pint-args.txt").exists())

        self.write({"composer.json": '{"require-dev": {"laravel/pint": "^1"}}', "a.php": ""})
        self.lint("pint", "a.php")
        self.assertEqual("--test --format=json a.php", (self.folder / "pint-args.txt").read_text().strip())

    def test_an_excluded_file_alone_runs_nothing(self) -> None:
        self.write({"pint.json": json.dumps({"exclude": ["legacy"]}), "legacy/a.php": ""})
        self.fake("pint")
        self.lint("pint", "legacy/a.php")
        self.assertFalse((self.folder / "pint-args.txt").exists())

    def test_rector_and_phpstan_skip_without_the_project_vendor(self) -> None:
        self.write({"phpstan-baselined.neon": "", "phpstan.neon": "", "rector.php": "<?php\n"})
        self.fake("phpstan")
        skipped = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual(0, skipped.returncode)
        self.assertIn("phpstan skipped, the project's vendor/ is missing, so run composer install", skipped.stderr)
        self.assertFalse((self.folder / "phpstan.txt").exists())

        self.write({"vendor/autoload.php": "<?php\n"})
        (self.programs / "php").unlink()
        (self.programs / "git").symlink_to(shutil.which("git"))
        normal, self.environment["PATH"] = self.environment["PATH"], str(self.programs)
        skipped = self.tool("php_lint", "rector", "a.php")
        self.assertEqual(
            (0, "php_lint: rector skipped, PHP is not installed here, so install PHP to check PHP files\n"),
            (skipped.returncode, skipped.stderr),
        )
        self.write({"devbox.json": '{"packages": {"php": "8.3"}}'}, self.folder)
        skipped = self.tool("php_lint", "rector", "a.php")
        self.assertIn(f"PHP comes from the devbox in {self.folder}, so run devbox install there", skipped.stderr)
        (self.folder / "devbox.json").unlink()
        self.environment["PATH"] = normal
        self.program("php", "true")
        refused = self.tool("php_lint", "rector", "a.php")
        self.assertEqual(1, refused.returncode)
        self.assertIn("rector is missing, so install PHP and composer global require rector/rector", refused.stderr)
        self.fake("rector")
        self.lint("phpstan", "a.php")
        self.lint("rector", "a.php")
        includes = (self.folder / "phpstan.txt").read_text().splitlines()
        self.assertEqual(["includes:", f"    - {self.repo}/phpstan-baselined.neon"], includes)
        self.lint("phpstan-strict", "a.php")
        strict = (self.folder / "phpstan.txt").read_text().splitlines()
        self.assertEqual(["parameters:", "    ignoreErrors!: []"], strict[2:4])
        self.assertTrue(strict[-1].endswith("/strict/tmp"))
        self.assertIn(f"(require '{self.repo}/rector.php')($config);", (self.folder / "rector.txt").read_text())
        self.assertIn(f"--config {self.folder}/cache/ai-context/php/", (self.folder / "rector-args.txt").read_text())

    def test_phpstan_checks_only_files_in_the_project_paths(self) -> None:
        dumped = {"paths": [f"{self.repo}/app"], "excludePaths": {"analyseAndScan": [f"{self.repo}/app/Legacy"]}}
        self.write({"phpstan.neon": "", "vendor/autoload.php": "<?php\n"})
        dumped_text = json.dumps(dumped)[:-1] + ', "ignoreErrors": "#\\<x\\\\<#"}'
        script = (
            f'[ "$1" != dump-parameters ] || {{ echo \'{dumped_text}\'; exit; }}\necho "$@" > {self.folder}/args.txt'
        )
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{script}\n"})
        (self.repo / "vendor/bin/phpstan").chmod(0o755)

        self.lint("phpstan", "tests/a.php", "app/Legacy/b.php")
        self.assertFalse((self.folder / "args.txt").exists())

        self.lint("phpstan", "tests/a.php", "app/c.php", "app/Legacy/b.php")
        self.assertTrue((self.folder / "args.txt").read_text().strip().endswith("--error-format=json app/c.php"))
        self.assertIn(" --memory-limit=4G ", (self.folder / "args.txt").read_text())

    def test_orb_setup_installs_the_php_tools_once_and_leaves_my_commit_file_alone(self) -> None:
        retired = "format * *.php python3 ~/.agents/tools/php_lint.py pint $FILES"
        self.write({"commit": f"lint * *.ts npx eslint $FILES\n{retired}\n"}, self.settings)
        self.program("composer", f"echo composer >> {self.folder}/installed.txt")
        self.program("sudo", f"echo sudo >> {self.folder}/installed.txt")
        self.program("php", "true")
        self.program("uv", "true")
        self.write({"a.php": ""}, self.home / "workspace/site")
        self.git("init", "-q", str(self.home / "workspace/site"))
        self.tool("orb")
        self.write({".config/composer/vendor/bin/rector": ""}, self.home)
        self.tool("orb")
        self.write({f".config/composer/vendor/bin/{name}": "" for name in ("pint", "phpstan")}, self.home)
        self.tool("orb")
        self.assertEqual(f"lint * *.ts npx eslint $FILES\n{retired}\n", (self.settings / "commit").read_text())
        self.assertEqual(["composer", "composer"], (self.folder / "installed.txt").read_text().split())
        (self.programs / "composer").unlink()
        (self.folder / "bare").mkdir()
        (self.folder / "bare/git").symlink_to(shutil.which("git"))
        self.environment["PATH"] = f"{self.programs}:{self.folder / 'bare'}"
        self.tool("orb")
        self.assertEqual(["composer", "composer"], (self.folder / "installed.txt").read_text().split())

    def test_orb_setup_signs_in_to_jira_and_puts_amp_first_in_devbox(self) -> None:
        signed_in = self.folder / "signed-in"
        login = f'echo "$@" >> {self.folder}/login.txt; cat > {self.folder}/token.txt; touch {signed_in}'
        self.program("acli", f'case "$3" in status) test -f {signed_in};; login) {login};; esac')
        self.environment |= {"ACLI_EMAIL": "me@example.com", "ACLI_API_TOKEN": "a-token"}
        self.program("composer", f"touch {self.folder}/composer-ran")
        self.program("sudo", "true")
        self.program("uv", "true")
        self.program("tflint", "true")
        project = self.home / "workspace/repo"
        self.write({".amp/bin/gh": "", ".amp/bin/composer": ""}, self.home)
        self.write(
            {"devbox.json": '{"env": {"PATH": "$PWD/devbox.d/bin:$PATH"}}', "devbox.d/bin/composer": ""}, project
        )
        self.git("init", "-q", str(project))

        outputs = [self.tool("orb") for _ in range(2)]

        self.assertNotIn("a-token", "".join(done.stdout + done.stderr for done in outputs))
        self.assertEqual(
            ["jira auth login --site example.atlassian.net --email me@example.com --token"],
            (self.folder / "login.txt").read_text().splitlines(),
        )
        self.assertEqual("a-token", (self.folder / "token.txt").read_text())
        self.assertEqual(self.home / ".amp/bin/gh", (project / "devbox.d/bin/gh").readlink())
        self.assertFalse((project / "devbox.d/bin/composer").is_symlink())
        excluded = (project / ".git/info/exclude").read_text().splitlines()
        self.assertEqual(["/devbox.d/bin/gh"], [line for line in excluded if not line.startswith("#")])
        self.assertFalse((self.folder / "composer-ran").exists())

    def test_the_project_wins_where_user_rules_conflict(self) -> None:
        self.assertEqual(
            {"preset": "laravel", "rules": {"a": True, "b": {"x": 1, "y": 2}}, "exclude": ["old"]},
            php_lint.layered(
                {"preset": "laravel", "rules": {"a": True, "b": {"x": 1, "y": 1}}},
                {"rules": {"b": {"y": 2}}, "exclude": ["old"]},
            ),
        )
