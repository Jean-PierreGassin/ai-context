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
LINES = [
    ("$post = $user->posts()->first();\n", "5 chain"),
    ("$post = $this->app->bind($name);\n", "5 chain"),
    ("$post = Event::find($id)?->settings();\n", "5 chain"),
    ("$user = User::factory()->create();\n$task = Task::query()->find($id);\n", None),
    ("$post = $user\n    ->posts()\n    ->first();\n", None),
    ("$this->send($user, new Message());\n", "5 new inside"),
    ("send(new Message(new Body($text)));\n", "5 new inside"),
    ("$this->handle((new Message)->build());\n", "5 new inside"),
    ("send(new Message($text));\n$page = (new Client)->get();\n", None),
    ("$total = " + " + ".join(["$order->subtotal"] * 8) + ";\n", "5 line over 120"),
    (f"$text = '{LONG_WORDS}';\n$prompt = <<<'TEXT'\n    first, {LONG_WORDS}\n    TEXT;\n", None),
    ("$ready = true;\nif ($ready) {\n    go();\n}\n", "6 control block"),
    ("function go(): void\n{\n    if (true) {\n        run();\n    }\n}\n", None),
    ("$this->send($user,\n    $message,\n);\n", "5 call broken"),
    ("$this->send(\n    $user, $message,\n);\n", "6 several arguments"),
    ("$this->send(\n    $user,\n    $this->get($one, $two),\n    ['a' => 1, 'b' => 2],\n);\n", None),
    ("$order->forceFill(['paid' => true]);\n", "5 forceFill"),
    ("$all = array_merge($all, $batch);\n", "5 array_merge"),
    ("$label = $ready ? 'yes' : 'no';\n", "5 ternary"),
    ("$name = $given ?? 'ready ? yes : no';\n$this->cache ??= [];\n\nfunction find(?Order $order): ?Order {}\n", None),
    ("$title = 'Invoice ' . $number;\n", "5 concatenation"),
    ("$title = \"Invoice {$number}\";\n$joined = 'a.b' . 'c';\n", None),
    ("$data = fetchOrders();\n", "5 generic name"),
    ("$dataset = fetchOrders();\n$all = array_merge(...$batches);\n", None),
    ("$found = in_array($status, [1, 2, true]);\n", "5 in_array"),
    ("$a = in_array($b, $c, true);\n$d = array_search($b, $c, strict: true);\n", None),
    ("$payload = json_decode($body, true);\n", "5 json_decode"),
    ("$payload = json_decode($body, flags: JSON_THROW_ON_ERROR);\n", None),
    ("function send(bool $urgent): void {}\n", "5 boolean name"),
    ("function record(Order $order, ?Throwable $error): void {}\n", "5 throwable"),
    (
        "function failed(?Throwable $error) {}\nfunction a(ApiError $error) {}\nfunction b(bool $isUrgent): bool {}\n",
        None,
    ),
    ("$this->currency ??= collect($all)\n    ->first();\n", "5 memoised"),
    (f"function pick($a): int\n{{{BRANCH * 3}\n    return $a;\n}}\n", "5 function with more than 3 returns"),
    (f"function pick($a): int\n{{{BRANCH * 2}\n    return $a;\n}}\n", None),
    ("// load the orders\n", "5 comment"),
    ("/**\n * Explains it.\n */\n", "6 comment or docblock prose"),
    ("/**\n * @param list<array{\n *     amount: int,\n * }> $orders\n */\n", None),
    (MODEL.format(kind="final ", parent="Model"), "5 final on an Eloquent model"),
    (MODEL.format(kind="", parent="Model"), "9 counter method"),
    (MODEL.format(kind="", parent="Tally"), None),
    ("sleep(3600);\n", "5 unnamed literal 3600"),
    ("function go()\n{\n    $word = 'x';\n\n    return run($word);\n}\n", "7 variable $word is used once"),
    ("function go($a)\n{\n    $size = $a->size;\n    $a->grow();\n\n    return $size;\n}\n", None),
    ("function go($a)\n{\n    $all = [];\n    $all[] = $a;\n    $id = $a->id;\n\n    return fn () => $id;\n}\n", None),
    (
        "class A\n{\n    const int MAX = 9;\n\n    function a()\n    {\n        return self::MAX;\n    }\n}\n",
        "7 constant MAX",
    ),
]


class PhpRulesTest(test_style.StyleCase):
    def test_lines(self) -> None:
        self.check(*[("app/Order.php", HEADER + source, expected) for source, expected in LINES])

    def test_tests(self) -> None:
        for source, expected in (
            ("it('works', function () {\n    $mock->with(Mockery::on($check));\n});\n", "6 Mockery::on"),
            ("it('works', function () {\n    Date::setTestNow('2026-01-01');\n});\n", "6 setTestNow"),
            ("it('works', function () {\n    $this->get('/admin/orders');\n});\n", "6 hardcoded path"),
            ("it('works', function () {\n    $this->get('/');\n    $this->get(route('home'));\n});\n", None),
            ("function makeUser(): void\n{\n}\n\nit('works', function () {\n});\n", "5 helper or dataset"),
            ("it('works', function () {\n});\n\nfunction makeUser(): void\n{\n}\n", None),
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
        self.repository.write("app/Order.php", "<?php\n\nfinal class Order\n{\n}\n")
        self.repository.commit()
        self.assertEqual(self.repository.found("app/Order.php", "<?php\n\nfinal class Invoice\n{\n}\n"), [])
