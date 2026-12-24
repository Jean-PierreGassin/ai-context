import json

from support import ToolTest

CLASS = "<?php\n\nfinal class A\n{\n%s\n}\n"
ONE = "    /**\n     * @return array<int>\n     */\n    public function one(\n        int $a,\n    ): array {\n        return [$a];\n    }\n"
TWO = "    /** @param  list<int>  $b */\n    #[Pure]\n    private static function two(array $b): int\n    {\n        return $b[0];\n    }"
OLD = """old='{"messages": [{"line": 11, "message": "old"}]}'\n"""
FOUND = "method docblock that PHPStan passes without (delete it)"


class PhpDocblocksTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("php", "true")
        self.environment["XDG_CACHE_HOME"] = str(self.folder / "cache")
        self.commit({"phpstan.neon": "", "vendor/autoload.php": "<?php\n", "a.php": CLASS % ""})

    def phpstan(self, without: str) -> None:
        script = f'[ "$1" = dump-parameters ] && exit\ncase "$*" in *--tmp-file*) echo "$@" >> {self.folder}/asked\n'
        script += (
            f'while [ "$1" != --tmp-file ]; do shift; done; edited="$2"; cp "$2" {self.folder}/edited; {without};;\n'
        )
        script += """*) echo '{"files": {}}';; esac"""
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{script}\n"})
        (self.repo / "vendor/bin/phpstan").chmod(0o755)

    def flagged(
        self, *files: str, needed: str = "nothing", error: str = "$edited (in context of class B)"
    ) -> list[int]:
        lost = f'{{"files": {{"{error}": {{"messages": [{{"line": 8, "message": "lost"}}]}}}}}}'.replace('"', '\\"')
        self.phpstan(f"""grep -qE '{needed}' "$edited" && echo '{{"files": {{}}}}' || echo "{lost}\"""")
        done = self.tool("php_lint", "phpstan", *files)
        self.assertEqual("", done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual([], [line for line in lines if not line.endswith(FOUND)])

        return [int(line.split(":")[1]) for line in lines]

    def test_a_new_method_docblock_is_flagged_unless_phpstan_loses_something(self) -> None:
        self.write({"a.php": CLASS % (ONE + TWO)})

        for needed, wanted in (("^", [5, 13]), ("@return", [13]), ("@param", [5]), ("neither", [])):
            for error in ("$edited (in context of class B)", f"{self.repo}/b.php"):
                with self.subTest(needed=needed, error=error):
                    self.assertEqual(wanted, self.flagged("a.php", needed=needed, error=error))

        self.flagged("a.php", needed="^")
        blanked = (CLASS % (ONE + TWO)).split("\n")
        blanked[4:7], blanked[12] = ["", "", ""], ""
        self.assertEqual(blanked, (self.folder / "edited").read_text().split("\n"))

    def test_docblocks_that_can_stand_in_for_each_other_are_not_both_flagged(self) -> None:
        self.write({"a.php": CLASS % (ONE + TWO)})
        self.assertEqual([5], self.flagged("a.php", needed="@return|@param"))

    def test_an_error_phpstan_already_had_does_not_keep_a_docblock(self) -> None:
        self.write({"a.php": CLASS % ONE})
        self.phpstan("""echo "{\\"files\\": {\\"$edited (in context of class B)\\": $old}}\"""")
        script = (self.repo / "vendor/bin/phpstan").read_text().replace("#!/bin/sh\n", "#!/bin/sh\n" + OLD)
        script = script.replace(
            """echo '{"files": {}}'""", """echo "{\\"files\\": {\\"$PWD/a.php (in context of class B)\\": $old}}\""""
        )
        self.write({"vendor/bin/phpstan": script})
        done = self.tool("php_lint", "phpstan", "a.php")
        self.assertEqual(["a.php:11: old", f"a.php:5: {FOUND}"], done.stdout.splitlines(), done.stderr)

    def test_other_docblocks_and_old_ones_stay(self) -> None:
        for name, body in (
            ("a property", "    /** @var list<int> */\n    private array $a;"),
            ("a template", ONE.replace("@return", "@template T\n     * @return")),
            ("a deprecation", ONE.replace("@return", "@deprecated\n     * @return")),
            ("no docblock", "    public function one(): array {}"),
        ):
            with self.subTest(name):
                self.write({"a.php": CLASS % body})
                self.assertEqual([], self.flagged("a.php", needed="^"))

        self.write({"tests/ATest.php": CLASS % ONE})
        self.assertEqual([], self.flagged("tests/ATest.php", needed="^"))
        self.commit({"a.php": CLASS % ONE})
        self.git("push", "-q", "origin", "HEAD:main")
        self.write({"a.php": CLASS % (ONE + TWO)})
        self.assertEqual([13], self.flagged("a.php", needed="^"))

    def test_every_changed_file_is_analysed_with_the_docblock_gone(self) -> None:
        self.write({"a.php": CLASS % ONE, "calls.php": "<?php\n$find();\n"})
        self.flagged("a.php", "calls.php")
        self.assertTrue(
            (self.folder / "asked").read_text().endswith("--instead-of a.php --error-format=json a.php calls.php\n")
        )

    def test_a_phpstan_without_an_answer_keeps_its_other_findings(self) -> None:
        self.write({"a.php": CLASS % ONE, "b.php": CLASS % ONE})

        for without in ("echo 'The \"--tmp-file\" option does not exist.' >&2; exit 1", "sleep 9"):
            with self.subTest(without):
                self.environment["LINT_SECONDS"] = "2"
                self.phpstan(without)
                found = json.dumps({"files": {f"{self.repo}/a.php": {"messages": [{"line": 5, "message": "new"}]}}})
                script = (self.repo / "vendor/bin/phpstan").read_text().replace('{"files": {}}', found)
                self.write({"vendor/bin/phpstan": script})
                done = self.tool("php_lint", "phpstan", "a.php", "b.php")
                self.assertEqual("a.php:5: new\n", done.stdout)
                self.assertIn("docblock check skipped for a.php, b.php", done.stderr)
