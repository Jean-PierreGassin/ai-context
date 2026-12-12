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

LONG_BODY = "".join(f"  run{number}()\n" for number in range(60))


class Repository:
    def __init__(self, folder: str) -> None:
        self.root = pathlib.Path(folder) / "shop"
        self.root.mkdir()
        (self.root / "known.md").write_text("KNOWN\n")
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://example.com/me/shop.git")
        self.commit()

    def git(self, *arguments: str) -> None:
        command = ["git", "-C", str(self.root), "-c", "user.name=test", "-c", "user.email=test@example.com"]
        subprocess.run([*command, "-c", "core.hooksPath=/dev/null", *arguments], check=True)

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

    def check(self, *cases: tuple[str, str, str | None]) -> None:
        for name, source, expected in cases:
            with self.subTest(name=name, source=source[:80]):
                found = self.repository.found(name, source)
                is_found = any(finding.startswith(expected) for finding in found) if expected else not found
                self.assertTrue(is_found, f"expected {expected}, got {found}")


class RulesTest(StyleCase):
    def test_comments(self) -> None:
        self.check(
            ("a.ts", "const a = 1; // b\n", "1 comment"),
            ("a.ts", "/* eslint-disable x */\n// @ts-ignore\nconst a = 'http://b';\nconst c = `\n// no\n`;\n", None),
            ("A.vue", "<template>\n  <!-- a -->\n</template>\n", "2 comment"),
            ("a.py", "a = 1  # b\n", "1 comment"),
            ("a.py", 'def run():\n    """Run.\n\n    # A\n    """\n    return 1  # noqa: X\n', None),
            ("a.sh", "#!/bin/sh\nset -euo pipefail\n# a\n", "3 comment"),
            ("a.sh", "set -euo pipefail\ncat <<EOF\n# A\nEOF\necho '# no'\n", None),
            ("a.rs", "/// A.\nfn parse<'a>(text: &'a str) {}\n", "1 comment"),
            ("a.go", "//go:build linux\n\npackage main\n", None),
            ("a.go", "// DO NOT EDIT.\npackage main // x\n", None),
            ("a.yml", "a: 1 # b\n", "1 comment"),
            ("a.css", "/* red */\n", "1 comment"),
            ("a.lua", "local a = 1 -- b\n", "1 comment"),
            ("a.json", '{"a": "// no"}\n', None),
        )

    def test_scripts(self) -> None:
        self.check(
            ("a.ts", "if (a.length === 0) return 0;\n", "1 if without"),
            ("a.ts", "if (go(a)) {\n  go();\n}\n", None),
            ("a.ts", 'const a = b ? "c" : d ? "e" : "f";\n', "1 more than one"),
            ("a.ts", 'const a = /^https?:/.test(b) ? "y" : c?.d ?? "n";\ntype P = { t?: T; c?: () => D };\n', None),
            ("A.vue", "<template>\n  <p :class=\"a ? 'on' : b ? 'm' : 'off'\" />\n</template>\n", "2 more than one"),
            ("A.vue", "<style scoped>\n</style>\n", "1 SFC <style>"),
            ("A.vue", "<template>\n</template>\n\n<script setup>\n</script>\n", "1 template before"),
            ("A.vue", "<script setup>\n</script>\n\n<template>\n</template>\n", None),
            ("a.sh", "#!/bin/sh\necho a\n", "1 new shell"),
            ("src/utils/a.ts", "export const a = 1;\n", "1 new file in"),
            ("services/a/b.ts", "export const a = 1;\n", None),
        )

    def test_shapes(self) -> None:
        nested = "def a(b):\n  for c in b:\n    if c:\n      while c:\n        {}:\n          run()\n"
        self.check(
            ("a.py", nested.format("if item"), "5 nested"),
            ("a.py", nested.format("with item"), None),
            ("a.go", "func a() {\n\tb--\n\tfor c {\n\tif d {\n\tif e {\n\tif f {\n\t}\n\t}\n\t}\n\t}\n}\n", "6 nested"),
            ("a.ts", f"function a() {{\n{LONG_BODY}}}\n", "1 function"),
            ("a.py", f"def a():\n{LONG_BODY}", "1 function"),
            ("a.sh", f"set -euo pipefail\na() {{\n{LONG_BODY}}}\n", "2 function"),
            ("a.ts", "if (a) {\n  return 1;\n} else if (b) {\n  go();\n}\n", "3 else"),
            ("a.ts", "if (a) {\n  for (const b of c) {\n    return b;\n  }\n} else {\n  go();\n}\n", None),
            ("a.go", "if a {\n\treturn 0\n} else {\n\treturn 1\n}\n", "3 else"),
            ("a.py", "if a:\n    b()\nelif c:\n    raise B(\n        c,\n    )\nelse:\n    d()\n", None),
            ("a.py", "if a:\n    raise B(\n        c,\n    )\nelse:\n    d()\n", "5 else"),
            ("a.sh", "set -euo pipefail\nif a; then\n  exit 1\nelse\n  b\nfi\n", "4 else"),
        )

    def test_unnamed_literals(self) -> None:
        self.check(
            ("a.ts", "go(1500);\n", "1 unnamed literal 1500"),
            ("a.py", "a += b * 37\n", "1 unnamed literal 37"),
            (
                "a.ts",
                "go({ a: 45 });\nlet b = 45;\nb = c * 0.35 + 12;\ngo(a, 0.5, b, 255);\ngo(0.0, b, 100, a, 1.0);\n",
                None,
            ),
            ("a.ts", "go(12, 40, 8, 16);\nrows = [\n  [12, 4, 'grass', 9],\n  14, -3,\n];\n", None),
            ("a.ts", "go(a, 3, 37);\n", "1 unnamed literal 3"),
            ("tests/a.ts", "go(1500);\n", None),
            ("config/a.ts", "go(1500);\n", None),
        )

    def test_names_used_once(self) -> None:
        self.check(
            ("a.py", "def a():\n    b = 'x'\n    run()\n    return b\n", "2 variable b is used once (put its value"),
            ("a.py", "def a(b):\n    c = b.size\n    run(\n        c,\n    )\n", "2 variable c"),
            ("a.py", "def a(b):\n    c = b.size\n    b.grow()\n    d, e = b\n    return c + e\n", None),
            ("a.py", "def a(b):\n    c = 'x'\n    for d in b:\n        run(c)\n", None),
            ("a.py", "def a(b):\n    c = 45\n    d = 'x'\n    if b:\n        d = 'y'\n    return run(c, d)\n", None),
            ("a.ts", "function a(b) {\n  const c = b.up && !b.d;\n  if (c) {\n    run();\n  }\n}\n", "2 variable c"),
            (
                "a.ts",
                "function a(b) {\n  const { c } = b;\n  const d = [];\n  d.add(c);\n  const e = b;\n  go(() => e);\n}\n",
                None,
            ),
            ("a.ts", "function a(b) {\n  const c = b.end;\n  while (b.at < c) {\n    b.go();\n  }\n}\n", None),
            ("a.py", "LIMIT = 3\ndef a():\n    return LIMIT\n", "1 constant LIMIT is used once"),
            ("a.py", "TOP = 3\nSEEN: list[str] = []\ndef a():\n    SEEN.append(TOP + TOP)\n", None),
            ("a.py", "KNOWN = 3\nTOP = 3\ndef a(\n    b=TOP,\n):\n    return KNOWN\n", None),
            ("a.ts", "const AGE = 9;\nexport const b = (c) => c > AGE;\n", "1 constant AGE"),
            ("a.ts", "const AGE = 9;\nexport const b = { c: () => 1, d: AGE };\n", None),
        )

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
        self.assertEqual(self.run_command(), (0, "no findings\n"))
        self.repository.write("a.sh", "echo a # old\necho b # c\n")
        status, output = self.run_command()
        self.assertEqual(status, 1)
        self.assertRegex(output, r"\A[0-9a-f]{8} a\.sh:2 comment or docblock prose: echo b # c\n\Z")

    def test_a_kept_finding_needs_a_reason_and_survives_a_shift(self) -> None:
        self.repository.write("a.py", "a = 1  # one\n")
        identity = self.run_command()[1].split()[0]
        kept = self.repository.root / ".git" / "agents-kept"
        kept.write_text(f"{identity}\n")
        self.assertEqual(self.run_command()[0], 1)
        kept.write_text(f"{identity} the API needs it\n")
        self.repository.write("a.py", "b = 1\na = 1  # one\n")
        self.assertEqual(self.run_command()[0], 0)
