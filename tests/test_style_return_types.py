import style
from test_style import StyleCase

PHP = "<?php\n\ndeclare(strict_types=1);\n\n"
WIDE = "nullable, union or mixed return type"


class ReturnTypesTest(StyleCase):
    def test_a_new_function_returns_one_type(self) -> None:
        self.check(
            ("a.php", PHP + "function a(): ?Refund\n{\n}\n", f"5 {WIDE}"),
            ("a.php", PHP + "function a(): Refund|Error\n{\n}\n", f"5 {WIDE}"),
            ("a.php", PHP + "function a(): mixed\n{\n}\n", f"5 {WIDE}"),
            ("a.php", PHP + "function a(\n    int $b,\n): ?Refund {\n}\n", f"7 {WIDE}"),
            ("a.php", PHP + "function a(?int $b): RefundResult\n{\n}\n", None),
            ("a.php", PHP + "$a = function ($x): ?int {\n};\n$b = fn ($x): ?int => $x;\n", None),
            ("views/a.blade.php", "@php\nfunction a(): ?int {}\n@endphp\n", None),
            ("a.py", "def a() -> Refund | None:\n    pass\n", f"1 {WIDE}"),
            ("a.py", "def a() -> Optional[dict[str, list[int]]]:\n    pass\n", f"1 {WIDE}"),
            ("a.py", "def a() -> typing.Union[Refund, Error]:\n    pass\n", f"1 {WIDE}"),
            ("a.py", "def a() -> Any:\n    pass\n", f"1 {WIDE}"),
            ("a.py", "def a() -> dict[str, int | None]:\n    pass\n", None),
            ("a.py", "def a() -> Callable[[Request], Response | None]:\n    pass\n", None),
            ("a.rs", "fn a() -> Option<Receipt> {\n    None\n}\n", None),
            ("a.ts", "export function a(): Refund | Failure {\n  return b();\n}\n", None),
        )

    def test_a_signature_the_parent_defines_keeps_its_type(self) -> None:
        self.check(
            (
                "a.php",
                PHP + "class A extends B\n{\n    #[\\Override]\n    public function c(): ?D\n    {\n    }\n}\n",
                None,
            ),
            ("a.php", PHP + "class A\n{\n    public function __get(string $b): mixed\n    {\n    }\n}\n", None),
            (
                "a.py",
                "class A(B):\n    @override\n    @cache(\n        maxsize=1,\n    )\n    def c(self) -> D | None:\n        pass\n",
                None,
            ),
            ("a.py", "class A:\n    def __exit__(self, *b) -> bool | None:\n        pass\n", None),
            ("a.py", "class A:\n    def __load(self) -> D | None:\n        pass\n", f"2 {WIDE}"),
        )

    def test_only_a_newly_wide_return_type_counts(self) -> None:
        source = PHP + "function a(int $b): ?int\n{\n}\n"
        self.ship({"a.php": source})
        renamed = source.replace("$b", "$c")
        self.write({"a.php": renamed})
        self.assertEqual([], style.findings(str(self.repo), {"a.php": {5: renamed.split("\n")[4]}}))
        widened = source.replace("function a(int $b): ?int", "function a(int $b): int\n{\n}\n\nfunction e(): ?int")
        self.write({"a.php": widened})
        found = style.findings(str(self.repo), {"a.php": {9: widened.split("\n")[8]}})
        self.assertEqual([f"9 {WIDE}"], [f"{each.line} {each.message}"[: len(WIDE) + 2] for each in found])
