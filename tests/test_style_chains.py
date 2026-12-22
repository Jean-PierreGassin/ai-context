import test_style
from test_style_php import HEADER


class ChainTest(test_style.StyleCase):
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

    def test_a_fluent_chain_of_four_calls_on_one_line_is_flagged(self) -> None:
        settings = "Setting::whereNotIn('id', $a->pluck('id'))->wherePlatform($b)->with('promoters')->get()"
        broken = (
            "Setting::whereNotIn('id', $a->pluck('id'))\n    ->wherePlatform($b)\n    ->with('promoters')\n    ->get()"
        )
        cases = [
            (f"$a = {settings};\n", "5 chain of more than three fluent calls"),
            (f"$a = {broken};\n", None),
            ("$a = $b->artists()->withTrashed()->with('region')->get();\n", "5 chain of more than three fluent calls"),
            (
                "$a = Setting::whereIn('id', $b)->with('c')->get()->filter->d();\n",
                "5 chain of more than three fluent calls",
            ),
            ("$a = Setting::whereIn('id', $b)->with('c')->get();\n", None),
            ("$a = User::factory()->seller()->verified()->create();\n", None),
            ("$a = $b->where('c', $d->e())->with('f')->get();\n", None),
        ]
        self.check(*[("app/Order.php", HEADER + source, expected) for source, expected in cases])
