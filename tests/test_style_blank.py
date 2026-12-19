from test_style import StyleCase

BLANK = "control block without a blank line above it"


class BlankLineTest(StyleCase):
    def test_a_blank_line_above_each_control_block(self) -> None:
        self.check(
            ("a.go", "func a() error {\n\tb, err := run()\n\tif err != nil {\n\t\treturn err\n\t}\n}\n", f"3 {BLANK}"),
            ("a.go", "func a() error {\n\tb, err := run()\n\n\tif err != nil {\n\t\treturn err\n\t}\n}\n", None),
            ("a.go", "func a() {\n\tswitch b {\n\tcase 1:\n\t\tfor {\n\t\t}\n\t}\n}\n", None),
            ("a.rs", "fn a() {\n    let b = go();\n    match b {\n        _ => {}\n    }\n}\n", f"3 {BLANK}"),
            (
                "a.rs",
                "fn a() {\n    let b =\n        if c { 1 } else { 2 };\n    for d in e {\n    }\n}\n",
                f"4 {BLANK}",
            ),
            ("a.py", "def a(b):\n    c = 1\n    for d in b:\n        go(d)\n", f"3 {BLANK}"),
            ("a.py", "def a(b):\n    return [\n        c\n        for c in b\n        if c\n    ]\n", None),
            ("a.ts", "function a() {\n  const b = go();\n  if (b) {\n    run();\n  }\n}\n", f"3 {BLANK}"),
            ("a.ts", "function a() {\n  if (b) {\n    run();\n  }\n}\n", None),
        )
