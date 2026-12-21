import style
from test_style import StyleCase

GO_STEP = "\n\tif {} {{\n\t\treturn {}\n\t}}\n"


class LanguagesTest(StyleCase):
    def test_a_shell_script_without_a_suffix_is_known_by_its_shebang(self) -> None:
        script = "#!/usr/bin/env bash\n# install the tools\necho a\n"
        self.check(
            (".agents/setup", script, "1 new shell script without set -euo pipefail"),
            (".agents/setup", script, "2 comment"),
            ("bin/notes", "# install the tools\necho a\n", None),
        )
        self.write({".agents/setup": script})
        found = style.findings(str(self.repo), {".agents/setup": dict(enumerate(script.splitlines(), 1))})
        self.assertEqual({".agents/setup"}, {finding.path for finding in found})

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

    def test_returns_count_only_when_the_change_adds_a_return(self) -> None:
        guards = "".join(f"    if b == {name}:\n        return {name}\n" for name in "cdef")
        source = f"def a(b):\n    log(b)\n{guards}    return 0\n"
        self.write({"a.py": source})
        added = dict(enumerate(source.splitlines(), 1))

        def returns_found(numbers: set[int]) -> list[str]:
            found = style.findings(str(self.repo), {"a.py": {n: added[n] for n in numbers}})

            return [f"{finding.line} {finding.message}" for finding in found if "returns" in finding.message]

        self.assertEqual([], returns_found({2}))
        self.assertEqual(
            ["1 function with more than 3 returns (merge the branches or split the function)"], returns_found({2, 4})
        )
        self.ship({"a.py": source})
        self.write({"a.py": source.replace("return c", "return c + 1")})
        self.assertEqual([], returns_found({4}))

    def test_lines_over_120_in_every_language(self) -> None:
        long_sum = " + ".join(["total"] * 22)
        self.check(
            ("a.ts", f"const a = {long_sum};\n", "1 line over 120"),
            ("a.py", f"a = {long_sum}\n", "1 line over 120"),
            ("a.go", f"var a = {long_sum}\n", "1 line over 120"),
            ("a.py", f"a = '{'word ' * 40}'\n", None),
            ("A.vue", f'<template>\n  <div class="{"px-4 " * 25}" />\n</template>\n', "2 line over 120"),
            ("a.yml", f"a: {'b' * 130}\n", None),
        )
        self.ship({".prettierrc": "{}\n"})
        self.check(("a.ts", f"const a = {long_sum};\n", None))

    def test_test_framework_blocks_are_not_long_functions(self) -> None:
        body = "".join(f"  run{number}()\n" for number in range(60))
        self.check(
            ("tests/a.test.ts", f"describe('a', () => {{\n{body}}})\n", None),
            ("tests/a.test.ts", f"function helper() {{\n{body}}}\n", "1 function over 50 lines"),
        )

    def test_nuxt_utils_folders_are_allowed_only_in_a_nuxt_app(self) -> None:
        new_folder, source = "1 new file in a new utils", "export const a = 1;\n"
        self.check(("app/utils/a.ts", source, new_folder))
        config = "export default {};\n"
        self.ship({"web/nuxt.config.ts": config, "webapp/nuxt.config.ts": config, "app/nuxt.config.ts": config})
        self.check(
            ("web/app/utils/a.ts", source, None),
            ("web/utils/a.ts", source, None),
            ("webapp/utils/a.ts", source, None),
            ("web/server/utils/a.ts", source, None),
            ("web/app/helpers/a.ts", source, new_folder),
            ("web/app/refunds/utils/a.ts", source, new_folder),
            ("app/utils/a.ts", source, None),
            ("app/server/utils/a.ts", source, None),
            ("server/utils/a.ts", source, new_folder),
            ("lib/utils/a.ts", source, new_folder),
        )
