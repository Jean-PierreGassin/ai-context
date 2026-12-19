from test_style import StyleCase

GENERIC = "generic name (name what it holds)"


class GenericNamesTest(StyleCase):
    def test_generic_names_in_every_language(self) -> None:
        self.check(
            ("a.rs", "fn a() {\n    let mut result = go();\n}\n", f"2 {GENERIC}"),
            ("a.go", "func a() {\n\tresult, err := go()\n}\n", f"2 {GENERIC}"),
            ("a.py", "def a():\n    data: dict = {}\n", f"2 {GENERIC}"),
            ("a.ts", "const handler = go();\n", f"1 {GENERIC}"),
            ("a.swift", "let value = go()\n", f"1 {GENERIC}"),
            ("a.sh", "set -euo pipefail\nlocal item=x\n", f"2 {GENERIC}"),
            ("a.go", "func a() {\n\tfor _, item := range items {\n\t}\n}\n", None),
            ("a.bash", "set -euo pipefail\nresult=$(ls)\n", f"2 {GENERIC}"),
            ("a.py", "def a(\n    value: int = 0,\n):\n    post(\n        data=payload,\n    )\n", None),
            ("a.ts", "for (const item of items) {\n  go(item);\n}\n", None),
            ("a.ts", "useEffect(() => {\n  const data = load();\n});\n", f"2 {GENERIC}"),
            (
                "A.php",
                "<?php\n\ndeclare(strict_types=1);\n\nDB::transaction(function () {\n    $result = save();\n});\n",
                f"6 {GENERIC}",
            ),
            ("a.rs", 'fn a() {\n    let tiles = go("item");\n    let items = 1;\n}\n', None),
        )

    def test_a_repository_can_allow_a_word_that_names_its_domain(self) -> None:
        case = ("a.rs", "fn a() {\n    let item = loot();\n    let data = go();\n}\n")
        self.write({"style-check": "allow-name item thi*\n"}, self.settings)
        self.assertEqual(self.found(*case), [f"3 {GENERIC}"])
        self.write({"style-check": "allow-name item elsewhere\n"}, self.settings)
        self.assertEqual(len(self.found(*case)), 2)
