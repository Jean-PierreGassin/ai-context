from test_style import StyleCase

UNNAMED = "9 unnamed argument to the class's own method"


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
            ("a.php", php("$this->genre(\n            $b,\n        );"), UNNAMED),
            ("a.php", php("$this->genre(b: $this->genre($b));"), UNNAMED),
            ("a.php", php("$this->genre(b: $b);"), None),
            ("a.php", php("$this->genre(\n            b: $b,\n        );"), None),
            ("a.php", php("$this->genre(...$b);"), None),
            ("a.php", php("$b->map($this->genre(...));"), None),
            ("a.php", php("$this->reset();"), None),
            ("a.php", php("$this->join($b, $b);"), None),
            ("a.php", php("$this->info($b);"), None),
            ("a.php", php("$b->genre($b);"), None),
        )
