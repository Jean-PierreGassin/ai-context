import style
import test_style

HEADER = "<?php\n\ndeclare(strict_types=1);\n\n"
LONG_WORDS = "word " * 40
BRANCH = "\n    if ($a === $b) {\n        return $b;\n    }\n"

ACTION = """final class ShipAction
{{
    public function __construct(
        private readonly PackAction $pack,
        private readonly NotifyAction $notify,
        private readonly {third} $third,
    ) {{
    }}

    public function execute(Order $order): void
    {{
        {statement}
    }}

    private function logShipping(): void
    {{
        Log::info('shipped');
    }}
}}
"""
MODEL = """{kind}class Post extends {parent}
{{
    public function bump(): void
    {{
        $this->increment('views');
    }}
}}
"""


class PhpRulesTest(test_style.StyleCase):
    def test_expressions(self) -> None:
        cases = [
            ("$post = $a->b()->c();\n", "5 chain"),
            ("$post = $this->a->b($c);\n", None),
            ("$post = $this->a->b->c($d);\n$e = $row->alerts->has($f);\n", None),
            ("$post = Event::find($a)?->b();\n", "5 chain"),
            ("$a = User::factory()->create();\n$b = Task::query()->find($a);\n", None),
            ("$post = $a\n    ->b()\n    ->c();\n", None),
            ("$this->a($b, new C());\n", "5 new inside"),
            ("send(new A(new B($c)));\n", "5 new inside"),
            ("$this->a((new B)->c());\n", "5 new inside"),
            ("send(new A($b));\n$c = (new D)->get();\n", None),
            ("$this->actingAs(User::factory()->create());\n$a = $b->paginate(25);\n", None),
            ("a($b->c()->pluck('id')->all());\n", "5 chain of more than one call inside"),
            ("$a = $b->c()->pluck('e')->all();\n", None),
            ("$a = User::factory()->create(['b' => 1, 'c' => $d]);\n", "5 array with several"),
            ("$a = [\n    'b' => 1, 'c' => 2,\n];\n", "6 array with several"),
            ("$a = [\n    'b' => [1, 2],\n    'c' => $d->e([1]),\n];\n", None),
            ("event(new A(\n    $b,\n    $c->d(),\n));\n", None),
            ("event(new A($b, $c->d()));\n", "5 event(new ...) with several arguments"),
            ("event(new A(new B($c)));\n", "5 new inside"),
            ("expect($a)->toBe(1)->and($b)->toBeTrue();\n$m->shouldReceive('a')->once()->andReturn(1);\n", None),
            ("$a = User::query()->where('a', 1)->first();\nRoute::get('/a', A::class)->name('a');\n", None),
            ("$total = " + " + ".join(["$order->subtotal"] * 8) + ";\n", "5 line over 120"),
            (f"$text = '{LONG_WORDS}';\n$prompt = <<<'TEXT'\n    first, {LONG_WORDS}\n    TEXT;\n", None),
            ("$a = 1;\nif ($a) {\n    go();\n}\n", "6 control block"),
            ("function go(): void\n{\n    if (true) {\n        run();\n    }\n}\n", None),
            ("$this->a($b,\n    $c,\n);\n", "5 call broken"),
            ("$this->a(\n    $b, $c,\n);\n", "6 several arguments"),
            ("$this->a(\n    $b,\n    $this->c($d, $e),\n    ['a' => 1],\n);\n", None),
            ("$a->forceFill(['b' => 1]);\n", "5 forceFill"),
            ("$a = array_merge($a, $b);\n", "5 array_merge"),
            ("$a = $b ? 'c' : 'd';\n", "5 ternary (use if, match or a guard)"),
            ("$a = $b !== null ? $b->c : 'd';\n", "5 ternary on a null check (use ?? or ?->)"),
            ("$a = $b->fresh()->c;\n$d = $e->fresh()?->f;\n", "5 fresh() can return null"),
            ("$a = trim($b);\n$c = DB::select('SELECT TRIM(name) FROM a');\n", "6 MySQL TRIM() strips only spaces"),
            ("$a = $b ?: 'c';\n$d = $this->lookup->titles($e)->all();\n", None),
            ("$a = $b ?? 'c ? d : e';\n$this->f ??= [];\n\nfunction g(?H $h): H {}\n", None),
            ("$a = 'b ' . $c;\n", "5 concatenation"),
            ("$a = \"b {$c}\";\n$d = 'a.b' . 'c';\n", None),
            ("$data = go();\n", "5 generic name"),
            ("$dataset = go();\n$a = array_merge(...$b);\n", None),
            ("$a = in_array($b, [1, 2, true]);\n", "5 in_array"),
            ("$a = in_array($b, $c, true);\n$d = array_search($b, $c, strict: true);\n", None),
            ("$a = json_decode($b, true);\n", "5 json_decode"),
            ("$a = json_decode($b, flags: JSON_THROW_ON_ERROR);\n", None),
        ]
        self.check(*[("app/Order.php", HEADER + source, expected) for source, expected in cases])

    def test_declarations(self) -> None:
        cases = [
            ("function a(bool $urgent) {}\n", "5 boolean name"),
            ("function a(bool $disabled, bool $required) {}\n", None),
            ("function a(B $b, ?Throwable $c) {}\n", "5 throwable"),
            (
                "function failed(?Throwable $error) {}\nfunction a(ApiError $error) {}\nfunction b(bool $isUrgent): bool {}\n",
                None,
            ),
            ("$this->a ??= collect($b)\n    ->c();\n", "5 memoised"),
            (f"function pick($a)\n{{{BRANCH * 3}\n    return $a;\n}}\n", "5 function with more than 3 returns"),
            (f"function pick($a)\n{{{BRANCH * 2}\n    return $a;\n}}\n", None),
            ("// load\n", "5 comment"),
            ("/**\n * Explains it.\n */\n", "6 comment or docblock prose"),
            ("/**\n * @param list<array{\n *     amount: int,\n * }> $orders\n */\n", None),
            (MODEL.format(kind="final ", parent="Model"), "5 final on an Eloquent model"),
            (MODEL.format(kind="", parent="Model"), "9 counter method"),
            (MODEL.format(kind="", parent="Tally"), None),
            ("sleep(3600);\n", "5 unnamed literal 3600"),
            ("function go()\n{\n    $word = 'x';\n\n    return run($word);\n}\n", "7 variable $word is used once"),
            ("function go($a)\n{\n    $size = $a->size;\n    $a->grow();\n\n    return $size;\n}\n", None),
            (
                "function go($a)\n{\n    $all = [];\n    $all[] = $a;\n    $id = $a->id;\n\n    return fn () => $id;\n}\n",
                None,
            ),
        ]
        self.check(*[("app/Order.php", HEADER + source, expected) for source, expected in cases])

    def test_tests(self) -> None:
        for source, expected in (
            ("it('a', function () {\n    $b->with(Mockery::on($c));\n});\n", "6 Mockery::on"),
            ("it('a', function () {\n    Date::setTestNow('2026');\n});\n", "6 setTestNow"),
            ("it('a', function () {\n    $this->get('/admin/orders');\n});\n", "6 hardcoded path"),
            ("it('a', function () {\n    $this->get('/');\n    $this->get(route('home'));\n});\n", None),
            ("function makeUser()\n{\n}\n\nit('a', function () {\n});\n", "5 helper or dataset"),
            ("it('a', function () {\n});\n\nfunction makeUser()\n{\n}\n", None),
        ):
            self.check(("tests/OrderTest.php", HEADER + source, expected))

    def test_whole_files(self) -> None:
        action = HEADER + ACTION
        self.check(
            ("app/ShipAction.php", action.format(third="LogAction", statement="$a = 1;"), "7 more than 2 Actions"),
            ("app/ShipAction.php", action.format(third="Clock", statement="Log::info('x');"), "16 Log call in execute"),
            ("app/ShipAction.php", action.format(third="Clock", statement="$a = 1;"), None),
            ("tests/TestCase.php", HEADER + "abstract class TestCase\n{\n}\n", "1 addition to the base TestCase"),
            ("app/Order.php", "<?php\n\nfinal class Order\n{\n}\n", "1 new file without declare"),
            ("views/page.blade.php", "# Heading\n<p>{{ $active ? 'on' : 'off' }}</p>\n", None),
        )

    def test_a_rewritten_file_is_not_a_new_one(self) -> None:
        self.ship({"app/Order.php": "<?php\n\nfinal class Order\n{\n}\n"})
        self.assertEqual(self.found("app/Order.php", "<?php\n\nfinal class Invoice\n{\n}\n"), [])

    def test_tests_sit_where_the_project_puts_them(self) -> None:
        self.ship({"tests/Integration/.keep": "", "app/Services/Payments/Gateway.php": "<?php\n"})
        start = "<?php\n\ndeclare(strict_types=1);\n\n"
        database, plain = (
            f"{start}it('pays', function () {{\n    User::factory()->create();\n}});\n",
            f"{start}it('adds');\n",
        )
        moved = "database test in tests/Unit (a test that uses the database goes under tests/Integration)"
        self.check(
            ("tests/Unit/Services/Payments/GatewayTest.php", database, f"6 {moved}"),
            ("tests/Integration/Services/Payments/GatewayTest.php", database, None),
            ("tests/Unit/Money/GatewayTest.php", plain, "1 test outside its source's path"),
            ("tests/Feature/Payments/GatewayTest.php", plain, None),
            ("app/Services/Payments/Refunds/Gateway.php", start, None),
            ("app/Services/Refunds.php", start, None),
            ("app/Support/Helpers/Money.php", start, "1 new file in a new utils/services/common/helpers folder"),
        )

    def test_only_a_new_helper_above_the_tests_counts(self) -> None:
        test = "tests/Feature/HelperTest.php"
        old = f"{HEADER}function makeUser(int $a)\n{{\n}}\n\nit('a', function () {{\n}});\n"
        self.ship({test: old})
        self.write({test: old.replace("int $a", "int $a, int $b")})
        lines = {5: "function makeUser(int $a, int $b)"}
        self.assertEqual(
            [], [f.message for f in style.findings(str(self.repo), {test: lines}) if "helper" in f.message]
        )
