#!/usr/bin/env bash
# shellcheck disable=SC2016 # PHP fixtures hold literal $variables
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-php-style-check-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly check="$repository_root/resources/payload/.agents/checks/php-style-check.py"
long_prose="$(printf 'word %.0s' {1..26})"
readonly long_prose

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

expect_absent() {
  local label="$1" pattern="$2" output="$3"

  if [[ ! "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

run_check() {
  local file="$temporary_root/$1" content="$2"

  mkdir -p "$(dirname -- "$file")"
  printf '%b' "$content" >"$file"
  awk -v path="$file" '{ print path ":" NR }' "$file" >"$temporary_root/added"
  ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$file" || true
}

run_check_lines() {
  local file="$temporary_root/$1" content="$2" lines="$3" number

  mkdir -p "$(dirname -- "$file")"
  printf '%b' "$content" >"$file"
  : >"$temporary_root/added"

  for number in $lines; do
    printf '%s:%s\n' "$file" "$number" >>"$temporary_root/added"
  done

  ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$file" || true
}

output="$(run_check Chain.php '<?php\n$this->app->bind(fn () => 1);\nactingAs(User::factory()->admin()->create());\n$this->app\n    ->bind(fn () => 1);\n')"
expect 'a property then a call is a chain' 'Chain.php:2 chain with more than one link' "$output"
expect 'chained calls are a chain' 'Chain.php:3 chain with more than one link' "$output"
expect_absent 'a split chain is silent' 'Chain.php:[45] ' "$output"

output="$(run_check Static.php '<?php\n$settings = Event::find($id)?->defaultSettings();\nOrganizerSettings::organizer($id)->update([]);\n$task = Task::query()->find($id);\n$user = User::factory()->create();\n$found = Event::find($id);\n$value = $event?->settings()?->first();\n$coupon = CreditCoupon::factory([1])->create();\nreturn self::of($value)->integer(1);\n')"
expect 'a static call then a nullsafe link is a chain' 'Static.php:2 chain with more than one link' "$output"
expect 'a static call then a link is a chain' 'Static.php:3 chain with more than one link' "$output"
expect_absent 'a query builder with one link is silent' 'Static.php:4 ' "$output"
expect_absent 'a factory with one no-argument call is silent' 'Static.php:5 ' "$output"
expect_absent 'a single static call is silent' 'Static.php:6 ' "$output"
expect 'nullsafe calls are a chain' 'Static.php:7 chain with more than one link' "$output"
expect_absent 'a factory with arguments and one no-argument call is silent' 'Static.php:8 ' "$output"
expect 'a self static call then a link is a chain' 'Static.php:9 chain with more than one link' "$output"

output="$(run_check Heredoc.php "<?php\n\$prompt = <<<'PROMPT'\n    For each address, work out its requests, the paths it asked for,\n    then call \$this->a->b() and it's done\n    $long_prose\n    PROMPT;\n")"
expect_absent 'heredoc prose is not a broken call' 'Heredoc.php:3 ' "$output"
expect_absent 'heredoc prose is not a chain' 'Heredoc.php:4 ' "$output"
expect_absent 'a long heredoc line is data, not code' 'Heredoc.php:5 ' "$output"

output="$(run_check Long.php "<?php\n\$messages = [\n    'prompt' => '$long_prose',\n];\n\$total = \$order->subtotal + \$order->shipping + \$order->handling + \$order->insurance + \$order->taxes + \$order->duties + \$order->fees;\n\$text = 'first line\n$long_prose\n    end';\n")"
expect_absent 'a line long only because of its string is data, not code' 'Long.php:3 ' "$output"
expect 'a long line of code is still too long' 'Long.php:5 line over 120' "$output"
expect_absent 'a long line inside a multi-line string is data, not code' 'Long.php:7 ' "$output"

output="$(run_check Generated.php "<?php\n/**\n * @method static \\\\Illuminate\\\\Database\\\\Eloquent\\\\Builder<static>|ProductCategory whereSource(ProductCategorySource \$sourceType, int|string \$sourceId)\n * @property-read \\\\Illuminate\\\\Database\\\\Eloquent\\\\Collection<int, \\\\App\\\\Models\\\\ProductCategory> \$productCategoriesWithAVeryLongName\n * @param \\\\Illuminate\\\\Database\\\\Eloquent\\\\Builder<static>|\\\\App\\\\Models\\\\ProductCategory \$query the query to scope by its source type\n */\n")"
expect_absent 'a long generated @method line is not too long' 'Generated.php:3 ' "$output"
expect_absent 'a long generated @property-read line is not too long' 'Generated.php:4 ' "$output"
expect 'a long hand-written @param line is still too long' 'Generated.php:5 line over 120' "$output"

output="$(run_check Quoted.php "<?php\n\$prompt = 'first line\n    For each address, work out its requests, the paths it asked for,\n    end';\n")"
expect_absent 'multi-line string prose is not a broken call' 'Quoted.php:3 ' "$output"

output="$(run_check Docblock.php '<?php\n\n/**\n * @param  list<array{\n *     instructions: string,\n * }>  $questions\n *\n * This explains things in prose.\n */\n')"
expect_absent 'an array shape continuation is not prose' 'Docblock.php:[56] ' "$output"
expect 'docblock prose is still prose' 'Docblock.php:8 comment or docblock prose' "$output"

pest_helpers_on_top='<?php\n\ndeclare(strict_types=1);\n\nuse App\\Models\\User;\n\nfunction makeHelperUser(): User\n{\n    return User::factory()\n        ->create();\n}\n\ndataset("amounts", [1, 2]);\n\nit("works", function () {\n    expect(makeHelperUser())\n        ->not\n        ->toBeNull();\n});\n'
output="$(run_check tests/Feature/HelperTest.php "$pest_helpers_on_top")"
expect 'a helper above the first test is flagged' 'HelperTest.php:7 helper or dataset above a test' "$output"
expect 'a dataset above the first test is flagged' 'HelperTest.php:13 helper or dataset above a test' "$output"

output="$(run_check_lines tests/Feature/LegacyHelperTest.php "$pest_helpers_on_top" '16')"
expect_absent 'helpers the edit did not add are left alone' 'helper or dataset above' "$output"

output="$(run_check tests/Feature/HelperBottomTest.php '<?php\n\ndeclare(strict_types=1);\n\nit("works", function () {\n    expect(makeBottomUser())\n        ->toBeNull();\n});\n\nfunction makeBottomUser(): null\n{\n    return null;\n}\n\ndataset("amounts", [1, 2]);\n')"
expect_absent 'helpers and datasets below the tests are silent' 'helper or dataset above' "$output"

output="$(run_check Nested.php '<?php\n(new Platform)->sync($settings, $user);\n$client = (new Client)\n    ->withToken($token);\n    (new Client)\nreturn (new Client)->get();\nsend(new Message($text));\nsend(new Message(new Body($text)));\n$this->handle((new Message)->build());\nexpect(new Client)->toBeObject();\nif ((new Gate)->allows($user)) {\n')"
expect_absent 'a parenthesised new at the start of a statement is not an argument' 'Nested.php:[2-6] ' "$output"
expect_absent 'a sole simple new with arguments is silent' 'Nested.php:7 ' "$output"
expect 'new nested in new is still flagged' 'Nested.php:8 new inside an argument list' "$output"
expect 'a parenthesised new passed to a call is still flagged' 'Nested.php:9 new inside an argument list' "$output"
expect_absent 'a sole simple new argument is silent' 'Nested.php:10 ' "$output"
expect_absent 'a parenthesised new in a condition is not an argument' 'Nested.php:11 new' "$output"

output="$(run_check NewFile.php '<?php\n\nfinal class NewFile\n{\n}\n')"
expect 'a new file needs strict types' 'NewFile.php:1 new file without declare\(strict_types=1\)' "$output"

output="$(run_check_lines OldFile.php '<?php\n\nfinal class OldFile\n{\n}\n' '4')"
expect_absent 'an existing file without strict types is left alone' 'strict_types' "$output"

tracked_root="$temporary_root/tracked"
mkdir -p "$tracked_root"
printf '<?php\n\nfinal class Rewritten\n{\n}\n' >"$tracked_root/Rewritten.php"
git -C "$tracked_root" init -q
git -C "$tracked_root" add Rewritten.php
git -C "$tracked_root" -c user.name=test -c user.email=test@example.com commit -q -m tracked
output="$(run_check tracked/Rewritten.php '<?php\n\nfinal class Rewritten\n{\n    public int $count = 0;\n}\n')"
expect_absent 'a rewritten tracked file is not a new file' 'strict_types' "$output"

output="$(run_check_lines tests/Feature/BetweenTest.php '<?php\n\nit("first", function () {\n    expect(true)\n        ->toBeTrue();\n});\n\nfunction betweenHelper(): bool\n{\n    return true;\n}\n\nit("second", function () {\n    expect(betweenHelper())\n        ->toBeTrue();\n});\n' '8 9 10 11')"
expect 'a helper between tests is flagged' 'BetweenTest.php:8 helper or dataset above' "$output"

output="$(run_check views/page.blade.php '<div>{{ $name }}</div>\n')"
expect_absent 'a blade view needs no strict types' 'strict_types' "$output"

output="$(run_check Calls.php '<?php\n\ndeclare(strict_types=1);\n\n$order->forceFill(["shipped" => true]);\n$responses = array_merge($responses, $batch);\n$all = array_merge(...$responsesByBatch);\n$this->currency ??= collect($currencies)\n    ->first();\n$this->secret ??= $this->firstSecret();\n$page ??= orderPage(\n    selection: $selection,\n);\n')"
expect 'forceFill is flagged' 'Calls.php:5 forceFill' "$output"
expect 'array_merge into itself is flagged' 'Calls.php:6 array_merge into itself' "$output"
expect_absent 'a single array_merge is silent' 'Calls.php:7 ' "$output"
expect 'a memo over a pipeline is flagged' 'Calls.php:8 memoised pipeline' "$output"
expect_absent 'a one-line memo is silent' 'Calls.php:10 ' "$output"
expect_absent 'a memo over a broken call is silent' 'Calls.php:11 ' "$output"

output="$(run_check tests/Unit/MockTest.php '<?php\n\ndeclare(strict_types=1);\n\nit("sends", function () {\n    $mock->shouldReceive("send")\n        ->with(Mockery::on(fn (array $sent): bool => true));\n    Date::setTestNow("2026-09-16 09:01:00");\n    $this->get("/admin/orders");\n    $this->postJson(route("admin.orders.store"));\n});\n')"
expect 'Mockery::on is flagged in tests' 'MockTest.php:7 Mockery::on' "$output"
expect 'setTestNow is flagged in tests' 'MockTest.php:8 setTestNow' "$output"
expect 'a hardcoded request path is flagged in tests' 'MockTest.php:9 hardcoded path' "$output"
expect_absent 'a named route is silent' 'MockTest.php:10 ' "$output"

output="$(run_check Reporter.php '<?php\n\ndeclare(strict_types=1);\n\nfinal class Reporter\n{\n    public function record(Order $order, Throwable $throwable): void\n    {\n    }\n\n    public function recordLater(\n        Order $order,\n        RuntimeException $exception,\n    ): void {\n    }\n\n    public function failed(?Throwable $exception): void\n    {\n    }\n}\n')"
expect 'a throwable parameter is flagged' 'Reporter.php:7 throwable parameter' "$output"
expect 'a throwable parameter on its own line is flagged' 'Reporter.php:13 throwable parameter' "$output"
expect_absent 'the framework failed hook is silent' 'Reporter.php:17 ' "$output"

output="$(run_check Handler.php '<?php\n\ndeclare(strict_types=1);\n\nfinal class Handler\n{\n    public function attempt($task) { try { go(); } catch (Exception $exception) { } }\n\n    public function shouldReport(Throwable $throwable): bool\n    {\n    }\n\n    public function describe(ApiError $error): string\n    {\n    }\n\n    public function wrap(Task|RuntimeException $subject): void\n    {\n    }\n}\n')"
expect_absent 'a catch in a one-line body is not a parameter' 'Handler.php:7 ' "$output"
expect_absent 'a framework reporting hook is silent' 'Handler.php:9 ' "$output"
expect_absent 'a value object named Error is not a throwable' 'Handler.php:13 ' "$output"
expect 'a union with an exception is flagged' 'Handler.php:17 throwable parameter' "$output"

output="$(ADDED_LINES=/dev/null python3 -I -B "$check" "$temporary_root/Gone.php" 2>&1 || true)"
expect_absent 'a deleted file does not crash' 'Traceback' "$output"

output="$(run_check tests/Feature/HomeTest.php '<?php\n\ndeclare(strict_types=1);\n\nit("loads", function () {\n    $this->get("/")\n        ->assertOk();\n});\n')"
expect_absent 'the home page path is silent' 'HomeTest.php:6 hardcoded path' "$output"

output="$(run_check app/Actions/ShipOrderAction.php '<?php\n\ndeclare(strict_types=1);\n\nfinal class ShipOrderAction\n{\n    public function __construct(\n        private readonly PackOrderAction $packOrder,\n        private readonly NotifyCustomerAction $notifyCustomer,\n        private readonly RecordShipmentAction $recordShipment,\n        private readonly ShippingService $shipping,\n    ) {\n    }\n\n    public function execute(Order $order): void\n    {\n        Log::warning("shipping", ["id" => $order->id]);\n        $this->logShipping($order);\n    }\n\n    private function logShipping(Order $order): void\n    {\n        Log::info("shipping", ["id" => $order->id]);\n    }\n}\n')"
expect 'three injected actions are flagged' 'ShipOrderAction.php:7 3 Actions injected' "$output"
expect 'a log call in execute is flagged' 'ShipOrderAction.php:17 Log call in execute' "$output"
expect_absent 'a log call in its own method is silent' 'ShipOrderAction.php:23 ' "$output"

output="$(run_check app/Actions/PackOrderAction.php '<?php\n\ndeclare(strict_types=1);\n\nfinal class PackOrderAction\n{\n    public function __construct(\n        private readonly RecordShipmentAction $recordShipment,\n        private readonly NotifyCustomerAction $notifyCustomer,\n        private readonly ShippingService $shipping,\n    ) {\n    }\n}\n')"
expect_absent 'two injected actions are silent' 'Actions injected' "$output"

output="$(run_check_lines tests/TestCase.php '<?php\n\nabstract class TestCase extends BaseTestCase\n{\n    protected function setUp(): void\n    {\n        parent::setUp();\n        Http::fake();\n        Queue::fake();\n    }\n}\n' '8 9')"
expect 'an addition to the base TestCase is flagged' 'TestCase.php:8 addition to the base TestCase' "$output"
expect_absent 'the base TestCase is flagged once per file' 'TestCase.php:9 ' "$output"

output="$(run_check Ternary.php '<?php\n\ndeclare(strict_types=1);\n\n$label = $ready ? "yes" : "no";\n$name = $given ?: "guest";\n$name = $given ?? "guest";\n$this->cache ??= [];\n$city = $user?->address;\n$question = "ready ? yes : no";\n$size = $wide\n    ? "large"\n    : "small";\n\nfunction find(?Order $order): ?Order\n{\n    return $order;\n}\n\n/**\n * @return ($strict is true ? Order : null)\n */\n// fall back ? maybe : no\n')"
expect 'a ternary is flagged' 'Ternary.php:5 ternary' "$output"
expect 'a short ternary is flagged' 'Ternary.php:6 ternary' "$output"
expect 'a wrapped ternary is flagged' 'Ternary.php:12 ternary' "$output"
expect_absent 'null coalescing, nullsafe and nullable types are not ternaries' 'Ternary.php:(7|8|9|15) ' "$output"
expect_absent 'a question mark in a string is not a ternary' 'Ternary.php:10 ' "$output"
expect_absent 'a conditional return type in a docblock is not a ternary' 'Ternary.php:21 ' "$output"
expect_absent 'a question mark in a comment is not a ternary' 'Ternary.php:23 ternary' "$output"

output="$(run_check Strict.php '<?php\n\ndeclare(strict_types=1);\n\n$found = in_array($status, $allowed);\n$found = in_array($status, $allowed, true);\n$found = in_array($status, $allowed, strict: true);\n$key = array_search($status, $allowed);\n$found = in_array(\n    $status,\n    $allowed,\n);\n$listed = in_array($code, [1, 2, 3]);\n$listed = in_array($code, [1, 2, 3], true);\n')"
expect 'a loose in_array is flagged' 'Strict.php:5 in_array without strict' "$output"
expect 'a loose array_search is flagged' 'Strict.php:8 array_search without strict' "$output"
expect 'commas inside an array are not a third argument' 'Strict.php:13 in_array without strict' "$output"
expect_absent 'strict calls are silent' 'Strict.php:(6|7|14) ' "$output"
expect_absent 'a multi-line call is left alone' 'Strict.php:9 ' "$output"

output="$(run_check Json.php '<?php\n\ndeclare(strict_types=1);\n\n$payload = json_decode($body, true);\n$payload = json_decode($body, true, 512, JSON_THROW_ON_ERROR);\n$body = json_encode($payload);\n$body = json_encode($payload, JSON_THROW_ON_ERROR);\n$payload = json_decode(\n    $body,\n    flags: JSON_THROW_ON_ERROR,\n);\n')"
expect 'json_decode without the throw flag is flagged' 'Json.php:5 json_decode without JSON_THROW_ON_ERROR' "$output"
expect 'json_encode without the throw flag is flagged' 'Json.php:7 json_encode without JSON_THROW_ON_ERROR' "$output"
expect_absent 'json calls with the throw flag are silent' 'Json.php:(6|8|9) ' "$output"

output="$(run_check Concat.php '<?php\n\ndeclare(strict_types=1);\n\n$title = "Invoice " . $number;\n$path = $directory . "/index.php";\n$heading = $this->title . ":";\n$url = "https://example.com/" . $path;\n$title = "Invoice $number";\n$joined = "a.b" . "c";\n$message .= "done";\n$total = $count; // "a" . $b\n')"
expect 'a string then a variable is flagged' 'Concat.php:5 concatenation' "$output"
expect 'a variable then a string is flagged' 'Concat.php:6 concatenation' "$output"
expect 'a property then a string is flagged' 'Concat.php:7 concatenation' "$output"
expect 'a url string then a variable is flagged' 'Concat.php:8 concatenation' "$output"
expect_absent 'interpolation, literals and appends are silent' 'Concat.php:(9|10|11) ' "$output"
expect_absent 'concatenation in a trailing comment is silent' 'Concat.php:12 concatenation' "$output"

output="$(run_check Names.php '<?php\n\ndeclare(strict_types=1);\n\n$data = fetchOrders();\n$result = $gateway->charge();\n$orders = fetchOrders();\n$dataset = load();\n$matches = $value === $expected;\n$item = $orders[0];\n$labels = [\n    $value => $label,\n];\n')"
expect 'a generic data name is flagged' 'Names.php:5 generic name' "$output"
expect 'a generic result name is flagged' 'Names.php:6 generic name' "$output"
expect 'a generic item name is flagged' 'Names.php:10 generic name' "$output"
expect_absent 'specific names, comparisons and array keys are silent' 'Names.php:(7|8|9|12) ' "$output"

output="$(run_check Bools.php '<?php\n\ndeclare(strict_types=1);\n\nfinal class Mailer\n{\n    public function __construct(\n        private readonly bool $force,\n        private readonly bool $isQueued,\n        private readonly bool $issued,\n        private readonly ?bool $hasCopy,\n    ) {\n    }\n\n    /**\n     * @param bool $urgent\n     */\n    public function send(bool $urgent = false): bool\n    {\n        return (bool) $this->force;\n    }\n}\n')"
expect 'a promoted bool without a prefix is flagged' 'Bools.php:8 boolean name' "$output"
expect 'a bool starting with is but no question is flagged' 'Bools.php:10 boolean name' "$output"
expect 'a bool parameter without a prefix is flagged' 'Bools.php:18 boolean name' "$output"
expect_absent 'prefixed bools, docblocks and casts are silent' 'Bools.php:(9|11|16|20) ' "$output"

output="$(run_check Models.php '<?php\n\ndeclare(strict_types=1);\n\nfinal class Order extends Model\n{\n}\n\nfinal class Membership extends Pivot\n{\n}\n\nfinal class OrderData extends Data\n{\n}\n\nclass Customer extends Authenticatable\n{\n}\n\nfinal class Invoice extends \\Illuminate\\Database\\Eloquent\\Model\n{\n}\n')"
expect 'a final model is flagged' 'Models.php:5 final on an Eloquent model' "$output"
expect 'a final pivot is flagged' 'Models.php:9 final on an Eloquent model' "$output"
expect 'a final model named by its full class is flagged' 'Models.php:21 final on an Eloquent model' "$output"
expect_absent 'a final data class and a plain model are silent' 'Models.php:(13|17) ' "$output"

output="$(run_check views/badge.blade.php '<span>{{ $active ? "on" : "off" }}</span>\n<p>{{ "Hi " . $name }}</p>\n')"
expect_absent 'blade views keep their ternaries and concatenation' 'badge.blade.php:[12] ' "$output"

if ((failures > 0)); then
  exit 1
fi

printf 'php-style-check tests passed\n'
