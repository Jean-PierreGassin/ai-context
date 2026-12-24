import json

from support import ToolTest

CLASS = "<?php\n\nfinal class A\n{\n%s\n}\n"
ONE = "    /**\n     * @return array<int>\n     */\n    public function one(\n        int $a,\n    ): array {\n        return [$a];\n    }\n"
TWO = "    /** @param  list<int>  $b */\n    #[Pure]\n    private static function two(array $b): int\n    {\n        return $b[0];\n    }"
FOUND = "method docblock that PHPStan passes without (delete it)"


class PhpDocblocksTest(ToolTest):
    def setUp(self) -> None:
        super().setUp()
        self.program("php", "true")
        self.environment["XDG_CACHE_HOME"] = str(self.folder / "cache")
        self.commit({"phpstan.neon": "", "vendor/autoload.php": "<?php\n", "a.php": CLASS % ""})

    def phpstan(self, without: str) -> None:
        script = f'[ "$1" = dump-parameters ] && exit\ncase "$*" in *--tmp-file*) echo "$@" > {self.folder}/asked\n'
        script += f'while [ "$1" != --tmp-file ]; do shift; done; cp "$2" {self.folder}/edited; {without};;\n'
        script += """*) echo '{"files": {}}';; esac"""
        self.write({"vendor/bin/phpstan": f"#!/bin/sh\n{script}\n"})
        (self.repo / "vendor/bin/phpstan").chmod(0o755)

    def flagged(self, *files: str, losing: tuple[tuple[str, int], ...] = ()) -> list[int]:
        paths = {path for path, _ in losing}
        errors = {path: [{"line": line, "message": "lost"} for at, line in losing if at == path] for path in paths}
        answer = {"files": {f"{self.repo}/{path}": {"messages": found} for path, found in errors.items()}}
        self.phpstan(f"echo '{json.dumps(answer)}'")
        done = self.tool("php_lint", "phpstan", *files)
        self.assertEqual("", done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual([], [line for line in lines if not line.endswith(FOUND)])

        return [int(line.split(":")[1]) for line in lines]

    def test_a_new_method_docblock_is_flagged_unless_phpstan_loses_something(self) -> None:
        self.write({"a.php": CLASS % (ONE + TWO)})

        for name, losing, wanted in (
            ("nothing", (), [5, 13]),
            ("in the first method", (("a.php", 11),), [13]),
            ("on the second docblock", (("a.php", 15),), [5]),
            ("in both", (("a.php", 8), ("a.php", 17)), []),
            ("outside the methods", (("a.php", 3),), []),
            ("in another file", (("b.php", 8),), []),
        ):
            with self.subTest(name):
                self.assertEqual(wanted, self.flagged("a.php", losing=losing))

        blanked = (CLASS % (ONE + TWO)).split("\n")
        blanked[4:7], blanked[12] = ["", "", ""], ""
        self.assertEqual(blanked, (self.folder / "edited").read_text().split("\n"))

    def test_other_docblocks_and_old_ones_stay(self) -> None:
        for name, body in (
            ("a property", "    /** @var list<int> */\n    private array $a;"),
            ("a template", ONE.replace("@return", "@template T\n     * @return")),
            ("a deprecation", ONE.replace("@return", "@deprecated\n     * @return")),
            ("no docblock", "    public function one(): array {}"),
        ):
            with self.subTest(name):
                self.write({"a.php": CLASS % body})
                self.assertEqual([], self.flagged("a.php"))

        self.write({"tests/ATest.php": CLASS % ONE})
        self.assertEqual([], self.flagged("tests/ATest.php"))
        self.commit({"a.php": CLASS % ONE})
        self.git("push", "-q", "origin", "HEAD:main")
        self.write({"a.php": CLASS % (ONE + TWO)})
        self.assertEqual([13], self.flagged("a.php"))

    def test_changed_files_that_name_the_method_are_analysed_with_it(self) -> None:
        self.write({"a.php": CLASS % ONE.replace("function one", "function scopeOpen")})
        self.write({"calls.php": "<?php\n$a->open(1);\n", "other.php": "<?php\n$a->opened(1);\n"})
        self.flagged("a.php", "calls.php", "other.php")
        self.assertTrue((self.folder / "asked").read_text().endswith("json a.php calls.php\n"))

    def test_a_phpstan_without_an_answer_keeps_its_other_findings(self) -> None:
        self.write({"a.php": CLASS % ONE})

        for without in ("echo 'The \"--tmp-file\" option does not exist.' >&2; exit 1", "sleep 9"):
            with self.subTest(without):
                self.environment["LINT_SECONDS"] = "2"
                self.phpstan(without)
                found = json.dumps({"files": {f"{self.repo}/a.php": {"messages": [{"line": 5, "message": "new"}]}}})
                script = (self.repo / "vendor/bin/phpstan").read_text().replace('{"files": {}}', found)
                self.write({"vendor/bin/phpstan": script})
                done = self.tool("php_lint", "phpstan", "a.php")
                self.assertEqual("a.php:5: new\n", done.stdout)
                self.assertIn("docblock check skipped for a.php", done.stderr)
