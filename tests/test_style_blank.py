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
            ("a.py", "def a(b):\n    c = 1\n    if (\n        b\n        and c\n    ):\n        go()\n", f"3 {BLANK}"),
            (
                "a.py",
                "def a(b):\n    c = [\n        d\n        for d in sorted(\n            b\n        )\n    ]\n    if os.path.exists(c):\n        go()\n",
                f"8 {BLANK}",
            ),
            (
                "a.rs",
                "fn a() {\n    let b = go();\n    if b\n        && c\n    {\n        run();\n    }\n}\n",
                f"3 {BLANK}",
            ),
            ("a.go", "func a() {\n\tb := go()\n\tif b &&\n\t\tc {\n\t\trun()\n\t}\n}\n", f"3 {BLANK}"),
            ("a.go", "func a() {\n\tb := go()\n\n\tif b &&\n\t\tc {\n\t\trun()\n\t}\n}\n", None),
            (
                "a.go",
                'func a() {\n\tb := go()\n\tmatch := b.Find(c)\n\tif match == "" {\n\t\trun()\n\t}\n}\n',
                f"4 {BLANK}",
            ),
            (
                "a.go",
                "func a() {\n\tb := go()\n\tif err := run(\n\t\tb,\n\t); err != nil {\n\t\treturn\n\t}\n}\n",
                f"3 {BLANK}",
            ),
            ("a.go", "func a() {\n\tb := go()\nloop:\n\tfor {\n\t\trun()\n\t}\n}\n", None),
            ("a.go", "func a() {\n\tb := go()\n\tloop[i] = x\n\tif x > 1 {\n\t\trun()\n\t}\n}\n", f"4 {BLANK}"),
            (
                "a.rs",
                "fn a() {\n    match b {\n        Some(c)\n            if c > 1 =>\n        {\n            go();\n        }\n    }\n}\n",
                None,
            ),
            ("a.ts", "function a() {\n  const b = go();\n  if (b) {\n    run();\n  }\n}\n", f"3 {BLANK}"),
            ("a.ts", "function a() {\n  if (b) {\n    run();\n  }\n}\n", None),
        )

    def test_wrapped_headers_and_their_lookalikes(self) -> None:
        self.check(
            ("a.rs", "impl LongTrait\n    for std::path::PathBuf\n{\n    fn a() {}\n}\n", None),
            ("a.rs", "impl LongTrait\n    for (A, B)\n{\n    fn a() {}\n}\n", None),
            (
                "a.rs",
                "fn a() {\n    b();\n    for (i, x) in items\n        .iter()\n    {\n        go();\n    }\n}\n",
                f"3 {BLANK}",
            ),
            ("a.go", "func a() {\n\tb := go()\n\tmatch |= flag\n\tif match > 1 {\n\t\trun()\n\t}\n}\n", f"4 {BLANK}"),
            ("a.go", "type A struct {\n\tb    int\n\tmatch bool\n\tinner struct {\n\t\tc int\n\t}\n}\n", None),
            ("a.rs", "fn a<F>(f: F)\nwhere\n    for<'x> F: Fn(&'x str),\n{\n    f(\"\");\n}\n", None),
            ("a.rs", "impl LongTrait\n    for LongType\n{\n    fn a() {}\n}\n", None),
            ("a.rs", "impl LongTrait\n    for str\n{\n    fn a() {}\n}\n", None),
            ("a.rs", "impl LongTrait\n    for dyn Other\n{\n    fn a() {}\n}\n", None),
            ("a.rs", "impl LongTrait\n    for &mut Foo\n{\n    fn a() {}\n}\n", None),
            ("a.rs", "impl LongTrait\n    for fn() -> u8\n{\n    fn a() {}\n}\n", None),
            (
                "a.rs",
                "fn a() {\n    b();\n    for &(c, d) in pairs\n        .iter()\n    {\n        go();\n    }\n}\n",
                f"3 {BLANK}",
            ),
        )
