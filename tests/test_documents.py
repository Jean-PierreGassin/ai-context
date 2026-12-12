import re

from support import TOOLS
from test_style import StyleCase

README = "# Thing\n\nThing sends each invoice to the bank.\n\n## Install\n\nRun it.\n"


class DocumentRulesTest(StyleCase):
    def test_products_are_named_in_one_section(self) -> None:
        readme = re.sub(r"(?ms)^## Compatibility\n.*?(?=^## )", "", (TOOLS.parents[1] / "README.md").read_text())

        for text in (readme, *(path.read_text() for path in TOOLS.parent.rglob("*.md"))):
            self.assertNotRegex(text, r"(?i)\b(?:claude(?!\.md)|codex|cursor|copilot|gemini|windsurf)\b")

    def test_json(self) -> None:
        packed = '{\n  "a": ["x", "y"],\n  "b": {"c": 1},\n  "d": [1, -2.5],\n  "e": [],\n  "f": {}\n}\n'
        wrong = [f"{number} JSON packed on a line (one entry per line)" for number in (2, 3)]
        self.assertEqual(wrong + wrong, self.found("a.json", packed) + self.found("a.jsonc", packed))
        self.assertEqual(
            [], self.found("a.json", '{\n  "a": [\n    "{,"\n  ]\n}\n') + self.found("fixtures/a.json", packed)
        )
        self.ship({".prettierrc": "{}\n"})
        self.assertEqual(wrong[1:], self.found("a.json", packed))
        self.ship({".gitattributes": "*.json linguist-generated\n"})
        self.assertEqual([], self.found("a.json", packed))

    def test_prose(self) -> None:
        self.check(
            ("a.md", "It runs \u2014 fast.\n", "1 em dash"),
            ("a.md", "A robust tool.\n", "1 sales word"),
            ("a.md", "## \U0001f525 Highlights\n", "1 emoji"),
            ("a.md", "I've updated the guide.\n", "1 chat reply"),
            ("a.md", "The game changes `robust`.\n\n```sh\n\u2014\n```\n", None),
        )

    def test_readme(self) -> None:
        self.ship({"LICENSE": "MIT\n"})
        self.check(
            ("README.md", f"{README}\n## License\n", None),
            ("README.md", README, "1 README without a licence"),
            ("README.md", README[len("# Thing") :], "1 README without a title"),
            ("README.md", README.replace("each invoice to", ""), "1 README without a sentence"),
            ("README.md", README.replace("Install", "Files"), "1 README without a section"),
        )
