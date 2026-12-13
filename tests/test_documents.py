from support import TOOLS
from test_style import StyleCase


class DocumentRulesTest(StyleCase):
    def test_products(self) -> None:
        for path in (TOOLS.parents[1] / "README.md", *TOOLS.parent.rglob("*.md")):
            with self.subTest(path.name):
                self.assertNotRegex(
                    path.read_text(),
                    r"(?i)\b(?:claude|codex|anthropic|openai|cursor|copilot|gemini|antigravity|windsurf)\b",
                )

    def test_json(self) -> None:
        packed = '{\n  "a": ["x", "y"],\n  "b": {"c": 1},\n  "d": [1, -2.5],\n  "e": [],\n  "f": {}\n}\n'
        wrong = [f"{number} JSON packed on a line (one entry per line)" for number in (2, 3)]
        self.assertEqual(wrong, self.found("a.jsonc", packed))
        self.assertEqual(
            [], self.found("a.json", '{\n  "a": [\n    "{,"\n  ]\n}\n') + self.found("fixtures/a.json", packed)
        )
        self.ship({".prettierrc": "{}\n"})
        self.assertEqual(wrong[1:], self.found("a.json", packed))
        self.ship({".gitattributes": "*.json linguist-generated\n"})
        self.assertEqual([], self.found("a.json", packed))

    def test_prose(self) -> None:
        self.check(
            ("a.md", "It \u2014 runs.\n", "1 em dash"),
            ("a.md", "## \u2757 Highlights\n", "1 emoji"),
            ("a.md", "The game changes `robust`.\n\n```sh\n\u2014\n```\n", None),
        )
