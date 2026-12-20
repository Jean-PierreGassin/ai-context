from test_style import StyleCase

GO_STEP = "\n\tif {} {{\n\t\treturn {}\n\t}}\n"


class LanguagesTest(StyleCase):
    def test_more_than_three_returns_in_every_language(self) -> None:
        go_guards = "".join(GO_STEP.format(f"b == {name}", name) for name in "cdef")
        go_errors = "".join(GO_STEP.format(f"err := run({name}); err != nil", "err") for name in "cdef")
        rust_guards = "".join(
            "    if {} {{\n        return {};\n    }}\n".format(f"b == {name}", name) for name in "cdef"
        )
        python_guards = "".join("    if {}:\n        return {}\n".format(f"b == {name}", name) for name in "cdef")
        self.check(
            ("a.go", f"func a(b int) error {{\n{go_guards}\treturn nil\n}}\n", "1 function with more than 3 returns"),
            ("a.go", f"func a(b int) error {{\n{go_errors}\treturn nil\n}}\n", None),
            ("a.rs", f"fn a(b: u8) -> u8 {{\n{rust_guards}    0\n}}\n", "1 function with more than 3 returns"),
            ("a.rs", "fn a() -> Result<u8> {\n    b()?;\n    c()?;\n    d()?;\n    e()?;\n    Ok(0)\n}\n", None),
            ("a.py", f"def a(b):\n{python_guards}    return 0\n", "1 function with more than 3 returns"),
            (
                "a.rs",
                f"fn a(v: Vec<u8>) -> u8 {{\n    v.iter().map(|b| {{\n{rust_guards}    0\n    }}).sum()\n}}\n",
                "2 function",
            ),
            (
                "a.rs",
                f"fn a(b: u8) -> u8 {{\n    match b {{\n        1 => {{\n{rust_guards}        }}\n    }}\n}}\n",
                "1 function",
            ),
            (
                "a.swift",
                f"func a(v: [Int]) -> [Int] {{\n    return v.map {{ b in\n{rust_guards}    }}\n}}\n",
                "2 function",
            ),
            (
                "a.swift",
                "@MainActor final class A {\n" + "".join(f"  let b{n} = {n}\n" for n in "0123456789" * 6) + "}\n",
                None,
            ),
        )

    def test_nuxt_utils_folders_are_allowed_only_in_a_nuxt_app(self) -> None:
        self.check(("app/utils/a.ts", "export const a = 1;\n", "1 new file in"))
        self.ship(
            {
                "web/nuxt.config.ts": "export default {};\n",
                "webapp/nuxt.config.ts": "export default {};\n",
                "app/nuxt.config.ts": "export default {};\n",
            }
        )
        self.check(
            ("web/app/utils/a.ts", "export const a = 1;\n", None),
            ("web/utils/a.ts", "export const a = 1;\n", None),
            ("webapp/utils/a.ts", "export const a = 1;\n", None),
            ("web/server/utils/a.ts", "export const a = 1;\n", None),
            ("web/app/helpers/a.ts", "export const a = 1;\n", "1 new file in"),
            ("web/app/refunds/utils/a.ts", "export const a = 1;\n", "1 new file in"),
            ("app/utils/a.ts", "export const a = 1;\n", None),
            ("app/server/utils/a.ts", "export const a = 1;\n", None),
            ("server/utils/a.ts", "export const a = 1;\n", "1 new file in"),
            ("lib/utils/a.ts", "export const a = 1;\n", "1 new file in"),
        )
