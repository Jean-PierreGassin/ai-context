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
  ADDED_LINES="$temporary_root/added" python3 -I "$check" "$file" || true
}

run_check_lines() {
  local file="$temporary_root/$1" content="$2" lines="$3" number

  mkdir -p "$(dirname -- "$file")"
  printf '%b' "$content" >"$file"
  : >"$temporary_root/added"

  for number in $lines; do
    printf '%s:%s\n' "$file" "$number" >>"$temporary_root/added"
  done

  ADDED_LINES="$temporary_root/added" python3 -I "$check" "$file" || true
}

output="$(run_check Chain.php '<?php\n$this->app->bind(fn () => 1);\nactingAs(User::factory()->admin()->create());\n$this->app\n    ->bind(fn () => 1);\n')"
expect 'a property then a call is a chain' 'Chain.php:2 chain with more than one link' "$output"
expect 'chained calls are a chain' 'Chain.php:3 chain with more than one link' "$output"
expect_absent 'a split chain is silent' 'Chain.php:[45] ' "$output"

output="$(run_check Heredoc.php "<?php\n\$prompt = <<<'PROMPT'\n    For each address, work out its requests, the paths it asked for,\n    then call \$this->a->b() and it's done\n    $long_prose\n    PROMPT;\n")"
expect_absent 'heredoc prose is not a broken call' 'Heredoc.php:3 ' "$output"
expect_absent 'heredoc prose is not a chain' 'Heredoc.php:4 ' "$output"
expect 'a long heredoc line is still too long' 'Heredoc.php:5 line over 120' "$output"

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

output="$(ADDED_LINES=/dev/null python3 -I "$check" "$temporary_root/Gone.php" 2>&1 || true)"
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

if ((failures > 0)); then
  exit 1
fi

printf 'php-style-check tests passed\n'
