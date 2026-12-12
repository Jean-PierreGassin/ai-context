from __future__ import annotations

import contextlib
import io
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "home" / "tools"))

import changes
import style

Case = tuple[str, str, str | None]
LONG_BODY = "".join(f"  run{number}()\n" for number in range(60))

COMMENTS: list[Case] = [
    ("a.ts", "const a = 1; // per hour\n", "1 comment"),
    ("a.ts", "/* eslint-disable x */\n// @ts-expect-error y\nconst link = 'https://a.b//c';\n", None),
    ("a.ts", "const notes = `\n// not a comment\n`;\n", None),
    ("A.vue", "<template>\n  <!-- the list -->\n</template>\n", "2 comment"),
    ("a.py", "total = 1  # count\n", "1 comment"),
    ("a.py", 'def run():\n    """Run.\n\n    # Heading\n    """\n    return 1  # noqa: X\n', None),
    ("a.sh", "#!/bin/sh\nset -euo pipefail\n# start\n", "3 comment"),
    ("a.sh", "#!/bin/sh\nset -euo pipefail\ncat <<EOF\n# Title\nEOF\necho '# no'\n", None),
    ("a.rs", "/// Parses.\npub fn parse<'a>(text: &'a str) {}\n", "1 comment"),
    ("a.go", "//go:build linux\n\npackage main\n", None),
    ("a.go", "// Code generated. DO NOT EDIT.\npackage main // x\n", None),
    ("a.yml", "up: 1 # start\n", "1 comment"),
    ("a.css", "/* red */\n", "1 comment"),
    ("a.lua", "local a = 1 -- one\n", "1 comment"),
    ("a.json", '{"comment": "// not code"}\n', None),
]
SCRIPTS: list[Case] = [
    ("a.ts", "if (items.length === 0) return 0;\n", "1 if without braces"),
    ("a.ts", "if (ready(one)) {\n  go();\n}\n", None),
    ("a.ts", 'const size = wide ? "a" : high ? "b" : "c";\n', "1 more than one ternary"),
    ("a.ts", 'const a = /^https?:/.test(b) ? "y" : c?.d ?? "n";\ntype P = { t?: string; c?: () => void };\n', None),
    ("A.vue", "<template>\n  <p :class=\"a ? 'on' : b ? 'm' : 'off'\" />\n</template>\n", "2 more than one ternary"),
    ("A.vue", "<style scoped>\n</style>\n", "1 SFC <style> block"),
    ("A.vue", "<template>\n</template>\n\n<script setup>\n</script>\n", "1 template before script"),
    ("A.vue", "<script setup>\n</script>\n\n<template>\n</template>\n", None),
    ("a.sh", "#!/bin/sh\necho a\n", "1 new shell script"),
    ("src/utils/dates.ts", "export const today = 1;\n", "1 new file in a utils"),
    ("services/billing/invoice.ts", "export const total = 1;\n", None),
]
NESTED_PYTHON = (
    "def price(items):\n  for item in items:\n    if item:\n      while item:\n        {}:\n          run()\n"
)
NESTED_GO = (
    "func a() {\n\tleft--\n\tfor b {\n\t\tif c {\n\t\t\tif d {\n\t\t\t\tif e {\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n"
)
SHAPES: list[Case] = [
    ("a.py", NESTED_PYTHON.format("if item"), "5 nested over 3"),
    ("a.py", NESTED_PYTHON.format("with item"), None),
    ("a.go", NESTED_GO, "6 nested over 3"),
    ("a.ts", f"export function build() {{\n{LONG_BODY}}}\n", "1 function over 50"),
    ("a.py", f"def build():\n{LONG_BODY}", "1 function over 50"),
    ("a.sh", f"set -euo pipefail\nbuild() {{\n{LONG_BODY}}}\n", "2 function over 50"),
    ("a.ts", "if (a) {\n  return 1;\n} else if (b) {\n  go();\n}\n", "3 else after"),
    ("a.ts", "if (a) {\n  for (const b of c) {\n    return b;\n  }\n} else {\n  go();\n}\n", None),
    ("a.go", "if a {\n\treturn 0\n} else {\n\treturn 1\n}\n", "3 else after"),
    ("a.py", "if a:\n    b()\nelif c:\n    raise ValueError(\n        c,\n    )\nelse:\n    d()\n", None),
    ("a.py", "if a:\n    raise ValueError(\n        c,\n    )\nelse:\n    d()\n", "5 else after"),
    ("a.sh", "set -euo pipefail\nif a; then\n  exit 1\nelse\n  b\nfi\n", "4 else after"),
]
LITERALS: list[Case] = [
    ("a.ts", "setTimeout(run, 1500);\n", "1 unnamed literal 1500"),
    ("a.py", "total += item * 37\n", "1 unnamed literal 37"),
    ("a.ts", "run({ timeout: 45 });\nlet limit = 45;\nlet half = width * 0.35 + 12;\n", None),
    ("a.ts", "mix(a, 0.5);\nfill(a, 255, 0.0);\nblend(a, 1.0, 100);\n", None),
    ("a.ts", "draw.rect(12, 40, 8, 16);\nrows = [\n  [12, 4, 'grass', 9],\n  14, -3,\n];\n", None),
    ("a.ts", "clamp(value, 3, 37);\n", "1 unnamed literal 3"),
    ("tests/a.ts", "setTimeout(run, 1500);\n", None),
    ("config/a.ts", "setTimeout(run, 1500);\n", None),
]
CONSTANTS: list[Case] = [
    ("a.py", "LIMIT = 3\n\n\ndef a():\n    return LIMIT\n", "1 constant LIMIT is used once"),
    ("a.py", "LIMIT = 3\n\n\ndef a():\n    return LIMIT + LIMIT\n", None),
    ("a.py", "LIMIT = 3\n\n\ndef a(\n    b=LIMIT,\n):\n    return b\n", None),
    ("a.py", "SEEN: list[str] = []\n\n\ndef a(b):\n    SEEN.append(b)\n", None),
    ("a.py", "KNOWN = 3\n\n\ndef a():\n    return KNOWN\n", None),
    ("a.ts", "const AGE = 9;\nexport const isOld = (age: number) => age > AGE;\n", "1 constant AGE is used once"),
    ("a.ts", "const AGE = 9;\nexport const ages = { one: () => 1, two: AGE };\n", None),
]


class Repository:
    def __init__(self, folder: str) -> None:
        self.root = pathlib.Path(folder) / "shop"
        self.root.mkdir()
        (self.root / "known.md").write_text("KNOWN\n")
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://example.com/me/shop.git")
        self.commit()

    def git(self, *arguments: str) -> None:
        identity = ("-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "core.hooksPath=/dev/null")
        subprocess.run(["git", "-C", str(self.root), *identity, *arguments], check=True)

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "files")

    def write(self, name: str, source: str) -> pathlib.Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)

        return path

    def found(self, name: str, source: str) -> list[str]:
        path = self.write(name, source)
        lines = dict(enumerate(source.splitlines(), 1))
        found = style.findings(str(self.root), {name: lines})
        path.unlink()

        return [f"{finding.line} {finding.message}" for finding in found]


class StyleCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repository = Repository(folder.name)
        settings = mock.patch.object(changes, "SETTINGS", pathlib.Path(folder.name))
        settings.start()
        self.addCleanup(settings.stop)

    def check(self, cases: list[Case]) -> None:
        for name, source, expected in cases:
            with self.subTest(name=name, source=source[:80]):
                found = self.repository.found(name, source)
                is_found = any(finding.startswith(expected) for finding in found) if expected else not found
                self.assertTrue(is_found, f"expected {expected}, got {found}")


class RulesTest(StyleCase):
    def test_rules(self) -> None:
        for cases in (COMMENTS, SCRIPTS, SHAPES, LITERALS, CONSTANTS):
            self.check(cases)

    def test_screaming_constants_need_the_setting(self) -> None:
        case = ("a.ts", "export const RETRY_MS = 300;\n")
        self.assertEqual(self.repository.found(*case), [])
        (changes.SETTINGS / "style-check").write_text("camel-case-constants sho*\n")
        self.assertEqual(self.repository.found(*case), ["1 SCREAMING_SNAKE_CASE constant (use camelCase)"])


class CommandTest(StyleCase):
    def run_command(self) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as output:
            status = style.main([str(self.repository.root)])

        return status, output.getvalue()

    def test_only_added_lines_count(self) -> None:
        self.repository.write("a.sh", "echo a # old\n")
        self.repository.commit()
        self.assertEqual(self.run_command(), (0, ""))
        self.repository.write("a.sh", "echo a # old\necho b # new\n")
        status, output = self.run_command()
        self.assertEqual(status, 1)
        self.assertRegex(output, r"\A[0-9a-f]{8} a\.sh:2 comment or docblock prose: echo b # new\n\Z")

    def test_a_kept_finding_needs_a_reason_and_survives_a_shift(self) -> None:
        self.repository.write("a.py", "a = 1  # one\n")
        identity = self.run_command()[1].split()[0]
        kept = self.repository.root / ".git" / "agents-kept"
        kept.write_text(f"{identity}\n")
        self.assertEqual(self.run_command()[0], 1)
        kept.write_text(f"{identity} the API needs it\n")
        self.repository.write("a.py", "b = 1\na = 1  # one\n")
        status, output = self.run_command()
        self.assertEqual((status, output.splitlines()[0]), (0, "kept:"))
        self.assertIn("the API needs it", output)


if __name__ == "__main__":
    unittest.main()
