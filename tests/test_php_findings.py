import json

from support import ToolTest

LISTED = """case "$*" in *--test*) printf '%s' '{"files": [{"path": "a.php"}]}'; exit 1;; esac\n"""


class PhpFindingsTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("php", "true")
        self.environment["XDG_CACHE_HOME"] = str(self.folder / "cache")

    def test_only_lines_the_commit_adds_are_reported_and_nothing_is_rewritten(self) -> None:
        self.commit({"pint.json": "{}", "rector.php": "<?php\n", "phpstan.neon": "", "vendor/autoload.php": "<?php\n"})
        self.commit({"a.php": "<?php\nold();\n"})
        self.write({"a.php": "<?php\nold();\nnew();\n"})
        diff = "--- Original\n+++ New\n@@ -1,3 +1,3 @@\n <?php\n-old();\n-new();\n+OLD();\n+NEW();\n"
        rector = {"file_diffs": [{"file": "a.php", "diff": diff, "applied_rectors": ["R\\Upper"]}]}
        phpstan = {"files": {"%s/a.php": {"messages": [{"line": 2, "message": "old"}, {"line": 3, "message": "new"}]}}}
        fakes = {
            "pint": f"{LISTED}tr a-z A-Z",
            "rector": f"printf '%s' '{json.dumps(rector)}'; exit 2",
            "phpstan": f'[ "$1" = dump-parameters ] || printf \'{json.dumps(phpstan)}\' "$PWD"; exit 1',
        }

        for tool, script in fakes.items():
            self.write({f"vendor/bin/{tool}": f"#!/bin/sh\n{script}\n"})
            (self.repo / "vendor/bin" / tool).chmod(0o755)
            done = self.tool("php_lint", tool, "a.php")
            self.assertEqual(1, done.returncode, done.stderr)
            self.assertEqual(["3"], [line.split(":")[1] for line in done.stdout.splitlines()], done.stdout)

        self.assertEqual("<?php\nold();\nnew();\n", (self.repo / "a.php").read_text())

    def test_a_broken_tool_or_its_errors_refuse_and_trait_findings_count(self) -> None:
        self.commit({"pint.json": "{}", "rector.php": "<?php\n", "phpstan.neon": "", "vendor/autoload.php": "<?php\n"})
        self.write({"a.php": "<?php\nnew();\n"})
        trait = {"files": {f"{self.repo}/a.php (in context of class C)": {"messages": [{"line": 2, "message": "new"}]}}}
        fakes = {
            "pint": (
                """printf '%s' '{"errors": [{"path": "a.php", "message": "Parse error"}]}'; exit 1""",
                "Parse error",
            ),
            "rector": ("echo 'rector.php is broken' >&2; exit 1", "rector.php is broken"),
            "phpstan": (f"[ \"$1\" = dump-parameters ] || printf '%s' '{json.dumps(trait)}'; exit 1", "a.php:2: new"),
        }

        for tool, (script, said) in fakes.items():
            self.write({f"vendor/bin/{tool}": f"#!/bin/sh\n{script}\n"})
            (self.repo / "vendor/bin" / tool).chmod(0o755)
            done = self.tool("php_lint", tool, "a.php")
            self.assertEqual(1, done.returncode, tool)
            self.assertIn(said, done.stdout + done.stderr)

    def test_a_formatter_reordering_old_lines_does_not_blame_an_added_one(self) -> None:
        self.commit({"pint.json": "{}", "a.php": "<?php\nzed();\nfoo();\n"})
        self.write({"a.php": "<?php\nzed();\nfoo();\nqux();\n"})
        self.write({"vendor/bin/pint": f"#!/bin/sh\n{LISTED}sort\n"})
        (self.repo / "vendor/bin/pint").chmod(0o755)
        done = self.tool("php_lint", "pint", "a.php")
        self.assertEqual((0, ""), (done.returncode, done.stdout))

    def test_phpstan_reports_new_errors_on_old_lines_it_saw_absent_at_head(self) -> None:
        self.commit({"phpstan.neon": "", "vendor/autoload.php": "<?php\n", "a.php": "<?php\nold();\n"})
        messages = """{"line": 2, "message": "old"}%s"""
        script = """[ "$1" = dump-parameters ] && exit\nnew=""; [ -f marker ] && new=', {"line": 2, "message": "new"}, {"line": 1, "message": "old"}'\n"""
        script += f"""printf '{{"files": {{"%s/a.php": {{"messages": [{messages}]}}}}}}' "$PWD" "$new"; exit 1"""
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{script}\n", "a.php": "<?php\nold();\nnew();\n", "marker": ""})
        (self.repo / "vendor/bin/phpstan").chmod(0o755)
        unseen = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual((0, ""), (unseen.returncode, unseen.stdout), unseen.stderr)
        self.write({"a.php": "<?php\nold();\n"})
        (self.repo / "marker").unlink()
        self.assertEqual(0, self.tool("php_lint", "phpstan", "a.php").returncode)
        self.write({"a.php": "<?php\nold();\nnew();\n", "marker": ""})
        done = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual(
            (1, ["a.php:2: old", "a.php:2: new", "a.php:1: old"]),
            (done.returncode, done.stdout.splitlines()),
            done.stderr,
        )

    def test_pint_naming_files_by_name_is_checked_and_one_without_stdin_is_skipped(self) -> None:
        self.commit({"pint.json": "{}", "a.php": "<?php\nold();\n"})
        self.write({"a.php": "<?php\nold();\nnew();\n"})
        named = f"""case "$*" in *--test*) printf '%s' '{{"files": [{{"name": "{self.repo.name}/a.php"}}]}}'; exit 1;; esac\n"""
        fakes = {
            f"{named}tr a-z A-Z": (1, "a.php:3: pint would reformat this line"),
            f"""{named}echo 'The "--stdin-filename" option does not exist.'; exit 1""": (0, ""),
        }

        for script, wanted in fakes.items():
            self.write({"vendor/bin/pint": f"#!/bin/sh\n{script}\n"})
            (self.repo / "vendor/bin/pint").chmod(0o755)
            done = self.tool("php_lint", "pint", "a.php")
            self.assertEqual(wanted, (done.returncode, done.stdout.strip()), done.stderr)

    def test_phpstan_runs_once_and_out_of_time_says_so(self) -> None:
        self.commit({"phpstan.neon": "", "vendor/autoload.php": "<?php\n", "a.php": "<?php\nold();\n"})
        self.write({"a.php": "<?php\nold();\nnew();\n"})
        messages = """{"line": 2, "message": "old"}, {"line": 3, "message": "new"}"""
        script = (
            f"""[ "$1" = dump-parameters ] && exit\necho run >> {self.folder}/runs.txt\nsleep "$SECONDS_TO_TAKE"\n"""
        )
        script += f"""printf '{{"files": {{"%s/a.php": {{"messages": [{messages}]}}}}}}' "$PWD"; exit 1"""
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{script}\n"})
        (self.repo / "vendor/bin/phpstan").chmod(0o755)
        self.environment["SECONDS_TO_TAKE"] = "0"
        done = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual(
            (1, ["a.php:3: new"], ["run"]),
            (done.returncode, done.stdout.splitlines(), (self.folder / "runs.txt").read_text().split()),
        )
        self.environment |= {"SECONDS_TO_TAKE": "9", "LINT_SECONDS": "2"}
        done = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual((1, "php_lint: phpstan timed out"), (done.returncode, done.stderr[:27]))

    def test_a_file_moved_with_plain_mv_next_to_a_new_repository_reports_only_its_new_line(self) -> None:
        self.commit({"phpstan.neon": "", "vendor/autoload.php": "<?php\n", "a.php": "<?php\nold();\n"})
        (self.repo / "a.php").unlink()
        self.write({"b.php": "<?php\nold();\nnew();\n", "marker": ""})
        self.git("init", "-q", str(self.repo / "nested"))
        messages = """{"line": 2, "message": "old"}%s"""
        script = """[ "$1" = dump-parameters ] && exit\nfor file; do :; done\n"""
        script += """new=""; [ -f marker ] && new=', {"line": 3, "message": "new"}'\n"""
        script += f"""printf '{{"files": {{"%s/%s": {{"messages": [{messages}]}}}}}}' "$PWD" "$file" "$new"; exit 1"""
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{script}\n"})
        (self.repo / "vendor/bin/phpstan").chmod(0o755)
        done = self.tool("php_lint", "phpstan", "b.php")
        self.assertEqual((1, ["b.php:3: new"]), (done.returncode, done.stdout.splitlines()), done.stderr)

    def test_larastan_that_cannot_boot_refuses_with_its_error_alone(self) -> None:
        self.commit({"phpstan.neon": "", "vendor/autoload.php": "<?php\n"})
        self.write({"a.php": "<?php\nnew();\n"})
        boot = "echo 'PHP Warning:  otel'; echo ' Laravel framework bootstrap failed'; echo 'Error: Class Memcached not found'"
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{boot}; echo 'Stack trace:'; echo '#0 vendor/a.php'; exit 1\n"})
        (self.repo / "vendor/bin/phpstan").chmod(0o755)
        done = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual(1, done.returncode)
        self.assertEqual(
            "Larastan could not start the Laravel app: Class Memcached not found. Check the .env and PHP extensions.",
            done.stderr.strip(),
        )

        limit = "PHPStan process crashed because it reached configured PHP memory limit: 128M"
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\necho 'Stack trace:'; echo '{limit}' >&2; exit 1\n"})
        self.assertEqual(limit, self.tool("php_lint", "phpstan", "a.php").stderr.strip())

        crash = "echo 'PHP Warning:  otel'; echo 'Error: Class Memcached not found'"
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{crash}; echo 'Stack trace:'; echo '#0 vendor/a.php'; exit 1\n"})
        done = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual((1, "Error: Class Memcached not found"), (done.returncode, done.stderr.strip()))
