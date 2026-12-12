import re

from support import TOOLS
from test_style import StyleCase

README = f"# Thing\n\n{'[a](b) ' * 60}\nIt sends bills to a bank.\n\n## Install\n\n```sh\n# go\n```\n"


class DocumentRulesTest(StyleCase):
    def test_products(self) -> None:
        readme = re.sub(r"(?ms)^## Compatibility\n.*?(?=^## )", "", (TOOLS.parents[1] / "README.md").read_text())

        for text in (readme, *(path.read_text() for path in TOOLS.parent.rglob("*.md"))):
            self.assertNotRegex(text, r"(?i)\b(?:claude(?!\.md)|codex|cursor|copilot|gemini|windsurf)\b")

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
            ("a.md", "A robust x.\n", "1 sales word"),
            ("a.md", "## \u26a0\ufe0f Highlights\n", "1 emoji"),
            ("a.md", "I've updated it.\n", "1 chat reply"),
            ("a.md", "The game changes `robust`.\n\n```sh\n\u2014\n```\n", None),
        )

    def test_readme(self) -> None:
        self.ship({"LICENSE": "MIT\n"})
        self.check(
            ("README.md", f"{README}\n## License\n", None),
            ("README.md", README, "1 README without a li"),
            ("README.md", README[len("# Thing") :], "1 README without a title"),
            ("README.md", README.replace("sends bills", ""), "1 README without a sent"),
            ("README.md", README.replace("Install", "Runtime"), "1 README without a sec"),
        )
