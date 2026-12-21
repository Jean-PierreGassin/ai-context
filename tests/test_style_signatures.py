import style
from test_style import StyleCase

PHP = "<?php\n\ndeclare(strict_types=1);\n\n"
PARAMETERS = "1 function with more than 4 parameters (pass an object or split the function)"


class SignatureTest(StyleCase):
    def test_at_most_four_parameters_and_five_for_a_constructor(self) -> None:
        self.check(
            ("a.ts", "function a(b, c, d, e) {\n  run();\n}\n", None),
            ("a.ts", "function a(\n  b,\n  c,\n  d,\n  e,\n  f,\n) {\n  run();\n}\n", PARAMETERS),
            ("a.ts", "export const a = (b: B, c: C, d: D, e: E, f: F): void => {\n  run();\n};\n", PARAMETERS),
            ("a.ts", "export const a = ({ b, c, d, e, f }: P) => {\n  run();\n};\n", None),
            ("a.ts", "run(b, c, d, e, f, (g) => {\n  go(g);\n});\n", None),
            ("a.ts", "class A {\n  constructor(b, c, d, e, f) {\n    run();\n  }\n}\n", None),
            ("a.py", "def a(self, b, c, d, e, *, f=1):\n    run()\n", PARAMETERS),
            ("a.py", "def a(self, b: dict[str, int], c, d, e):\n    run()\n", None),
            ("a.py", "def __init__(self, b, c, d, e, f):\n    run()\n", None),
            ("a.go", "func (r *R) a(b, c int, d, e string) {\n\trun()\n}\n", None),
            ("a.go", "func (r *R) a(b, c int, d, e, f string) {\n\trun()\n}\n", "1 function with more than 4"),
            ("a.rs", "fn a<F: Fn(u8, u8)>(&self, b: u8, c: F, d: u8, e: u8) {\n    run();\n}\n", None),
            ("a.php", PHP + "$a = function (B $b) use ($c, $d, $e, $f, $g) {\n    run();\n};\n", None),
            (
                "a.php",
                PHP + "final class A\n{\n    public function __construct(B $b, C $c, D $d, E $e, F $f, G $g)\n"
                "    {\n    }\n}\n",
                "7 function with more than 5 parameters",
            ),
        )

    def test_parameters_count_only_when_the_change_adds_one(self) -> None:
        source = "function a(b, c, d, e, f) {\n  run();\n}\n"
        self.ship({"a.ts": source})
        renamed = source.replace("f)", "g)")
        self.write({"a.ts": renamed})
        self.assertEqual([], style.findings(str(self.repo), {"a.ts": {1: renamed.split("\n")[0]}}))
        grown = source.replace("f)", "f, g)")
        self.write({"a.ts": grown})
        found = style.findings(str(self.repo), {"a.ts": {1: grown.split("\n")[0]}})
        self.assertEqual([PARAMETERS], [f"{each.line} {each.message}" for each in found])
