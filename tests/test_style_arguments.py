import style
from test_style import StyleCase

MESSAGE = "unnamed argument to the class's own method"
UNNAMED = f"9 {MESSAGE}"


def php(call: str) -> str:
    return (
        "<?php\n\ndeclare(strict_types=1);\n\nclass A\n{\n    public function run(B $b): void\n    {\n"
        f"        {call}\n    }}\n\n    private function genre(B $b): void\n    {{\n    }}\n\n"
        "    private function reset(): void\n    {\n    }\n\n    private function join(B ...$all): void\n    {\n    }\n}\n"
    )


class ArgumentsTest(StyleCase):
    def test_arguments_of_own_methods_are_named(self) -> None:
        self.check(
            ("a.php", php("$this->genre($b);"), UNNAMED),
            ("a.php", php("$this->genre('rock');"), UNNAMED),
            ("a.php", php("$this->genre(B::first());"), UNNAMED),
            ("a.php", php("$this->genre(\n            $b,\n        );"), f"10 {MESSAGE}"),
            ("a.php", php("$this->genre(b: $this->genre($b));"), UNNAMED),
            ("a.php", php("$this->genre(b: $b);"), None),
            ("a.php", php("$this->genre(\n            b: $b,\n        );"), None),
            ("a.php", php("$this->genre(b: new B('rock'));"), None),
            ("a.php", php("$this->genre(...$b);"), None),
            ("a.php", php("$b->map($this->genre(...));"), None),
            ("a.php", php("$this->reset();"), None),
            ("a.php", php("$this->join($b, $b);"), None),
            ("a.php", php("$this->info($b);"), None),
            ("a.php", php("$b->genre($b);"), None),
        )

    def test_a_sole_named_argument_may_build_its_object(self) -> None:
        self.check(
            ("a.php", php("$this->genre(b: new B(new C($b)));"), "9 new inside"),
            ("a.php", php("$this->genre(b: $b, c: new C());"), "9 new inside"),
        )

    def test_an_argument_added_to_a_call_over_several_lines(self) -> None:
        self.write({"a.php": php("$this->genre(\n            $b,\n            fn () => [$b, $c],\n        );")})

        for number, is_flagged in {9: False, 10: True, 11: True, 12: False}.items():
            lines = {"a.php": {number: ""}}
            found = [finding.message.startswith(MESSAGE) for finding in style.findings(str(self.repo), lines, "HEAD")]
            self.assertEqual(is_flagged, any(found), number)
