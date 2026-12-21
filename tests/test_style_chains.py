import test_style
from test_style_php import HEADER


class ArgumentChainTest(test_style.StyleCase):
    def test_a_chain_alone_on_an_argument_line_is_flagged(self) -> None:
        inside = "5 chain of more than one call inside"
        cases = [
            ("a(\n    [1],\n    $b->c('x')->pluck('id')->all(),\n);\n", "7 chain of more than one call inside"),
            ("a(\n    User::factory()->admin()->create(),\n);\n", "6 chain of more than one call inside"),
            ("$a = b([\n    'ids' => $c->d()->pluck('id')->all(),\n]);\n", "6 chain of more than one call inside"),
            ("a(\n    $b\n        ->c()\n        ->all(),\n    User::factory()->create(),\n);\n", None),
            ("a(\n    [1],\n    $b->c('x')->pluck('id')->all()\n);\n", "7 chain of more than one call inside"),
            ("a(\n    fn () => $b->c()->get(),\n);\n", "6 chain of more than one call inside"),
            ("$a = $b->c()->pluck('e')->all();\n", None),
            ("a([1], $b->c()->pluck('id')->all());\n", inside),
        ]
        self.check(*[("app/Order.php", HEADER + source, expected) for source, expected in cases])
