#!/usr/bin/env bash
# shellcheck disable=SC2016 # fixtures hold literal $variables
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-structure-style-check-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly check="$repository_root/resources/payload/.agents/checks/structure-style-check.py"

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

check_all() {
  local file="$temporary_root/$1"

  awk -v path="$file" '{ print path ":" NR }' "$file" >"$temporary_root/added"
  ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$file" || true
}

check_lines() {
  local file="$temporary_root/$1" lines="$2" number

  : >"$temporary_root/added"

  for number in $lines; do
    printf '%s:%s\n' "$file" "$number" >>"$temporary_root/added"
  done

  ADDED_LINES="$temporary_root/added" python3 -I -B "$check" "$file" || true
}

long_body() {
  local indent="$1" statement="$2" count="$3" number

  for number in $(seq 1 "$count"); do
    printf '%s%s\n' "$indent" "${statement//N/$number}"
  done
}

cat >"$temporary_root/Order.php" <<'EOF'
<?php

final class Order
{
    public function status(): string
    {
        if ($this->paid) {
            return 'paid';
        } else {
            return 'open';
        }
    }

    public function label(): string
    {
        if ($this->paid) {
            $label = 'paid';
        } else {
            $label = 'open';
        }

        if ($this->refunded) {
            throw new RuntimeException(
                'refunded',
            );
        } elseif ($this->late) {
            return 'late';
        }

        return $label;
    }

    public function deep(array $orders): void
    {
        foreach ($orders as $order) {
            if ($order->paid) {
                foreach ($order->lines as $line) {
                    if ($line->shipped) {
                        while ($line->pending()) {
                            if ($line->late) {
                                $line->flag();
                            }
                        }
                    }
                }
            }
        }
    }

    public function shallow(array $orders): void
    {
        foreach ($orders as $order) {
            if ($order->paid) {
                $order->ship();
            }
        }
    }

    public function wait(): void
    {
        sleep(3600);
        $timeoutSeconds = 30;
        $this->retry(times: 5);
        $first = $this->lines[0];
        $this->notify(2);
    }

    public const LIMIT = 50;

    public function defaults(int $pageSize = 25): void
    {
    }

    public function codes(): array
    {
        return [
            2560288 => 'first',
            465,
        ];
    }
}
EOF
output="$(check_all Order.php)"
expect 'an else after a return is flagged in PHP' 'Order.php:9 else after an early exit' "$output"
expect 'an elseif after a multi-line throw is flagged in PHP' 'Order.php:26 else after an early exit' "$output"
expect_absent 'an else after an assignment is silent' 'Order.php:18 ' "$output"
expect 'deep nesting is flagged at the block that goes too deep' 'Order.php:38 nested 4 control levels deep, more than 3' "$output"
expect_absent 'blocks inside a flagged block are not flagged again' 'Order.php:(39|40) ' "$output"
expect_absent 'shallow nesting is silent' 'Order.php:5[2-5] ' "$output"
expect 'an unnamed literal in a call is flagged' 'Order.php:61 unnamed literal 3600' "$output"
expect_absent 'a literal assigned to a name is silent' 'Order.php:62 ' "$output"
expect_absent 'a named argument is silent' 'Order.php:63 ' "$output"
expect_absent 'index zero is silent' 'Order.php:64 ' "$output"
expect_absent 'small literals are silent' 'Order.php:65 ' "$output"
expect_absent 'a constant definition is silent' 'Order.php:68 ' "$output"
expect_absent 'a default argument is silent' 'Order.php:70 ' "$output"
expect_absent 'a literal array key is silent' 'Order.php:77 ' "$output"
expect_absent 'a data row of literals is silent' 'Order.php:78 ' "$output"

output="$(check_lines Order.php '18 19')"
expect_absent 'lines the change did not add are silent' 'Order.php:(9|26|40|61) ' "$output"

{
  printf 'export function build(): string[] {\n  const parts: string[] = [];\n\n'
  long_body '  ' 'parts.push(`part N`);' 120
  printf '\n  return parts;\n}\n\nexport function short(): number {\n  return 1;\n}\n'
} >"$temporary_root/build.ts"
output="$(check_all build.ts)"
expect 'a long new function is flagged at its header' 'build.ts:1 function of 126 lines' "$output"
expect_absent 'a short function is silent' 'build.ts:1(2[89]|30) ' "$output"

output="$(check_lines build.ts '50')"
expect_absent 'one added line in an already long function is silent' 'function of' "$output"

cat >"$temporary_root/guard.ts" <<'EOF'
export function pick(ready: boolean): string {
  if (!ready) {
    return "later";
  } else if (ready) {
    return "now";
  }

  for (const item of items) {
    if (item.done) {
      continue;
    } else {
      item.start();
    }
  }

  return setTimeout(run, 1500) ? "now" : "later";
}
EOF
output="$(check_all guard.ts)"
expect 'an else if after a return is flagged in TypeScript' 'guard.ts:4 else after an early exit' "$output"
expect 'an else after a continue is flagged in TypeScript' 'guard.ts:11 else after an early exit' "$output"
expect 'an unnamed literal is flagged in TypeScript' 'guard.ts:16 unnamed literal 1500' "$output"

cat >"$temporary_root/report.py" <<'EOF'
import time

RETRIES = 5


def report(rows: list[str], timeout: int = 30) -> str:
    if not rows:
        return ""
    else:
        time.sleep(45)

    for row in rows:
        if row:
            for part in row:
                if part:
                    while part:
                        if part == "x":
                            break

    return run(rows, timeout=10)


def other(value: int) -> int:
    if value:
        value += 1
    else:
        value -= 1

    return value
EOF
output="$(check_all report.py)"
expect 'an else after a return is flagged in Python' 'report.py:9 else after an early exit' "$output"
expect_absent 'an else after an assignment is silent in Python' 'report.py:26 ' "$output"
expect 'deep nesting is flagged in Python' 'report.py:15 nested 4 control levels deep' "$output"
expect 'an unnamed literal is flagged in Python' 'report.py:10 unnamed literal 45' "$output"
expect_absent 'a module constant is silent' 'report.py:3 ' "$output"
expect_absent 'a keyword argument is silent' 'report.py:20 ' "$output"
expect_absent 'a default argument is silent in Python' 'report.py:6 ' "$output"

{
  printf 'def long_report():\n    rows = []\n\n'
  long_body '    ' 'rows.append(row_N)' 120
  printf '\n    return rows\n'
} >"$temporary_root/long_report.py"
output="$(check_all long_report.py)"
expect 'a long new function is flagged in Python' 'long_report.py:1 function of 125 lines' "$output"
expect_absent 'a number inside a name is not a literal' 'long_report.py:[0-9]+ unnamed' "$output"

cat >"$temporary_root/serve.go" <<'EOF'
package main

func serve(items []int) int {
	for _, item := range items {
		if item > 0 {
			for item > 0 {
				if item%7 == 0 {
					switch item {
					case 14:
						if item > 0 {
							return item
						}
					}
				}
			}
		}
	}

	if len(items) == 0 {
		return 0
	} else {
		return len(items)
	}
}
EOF
output="$(check_all serve.go)"
expect 'deep nesting is flagged in Go' 'serve.go:7 nested 4 control levels deep' "$output"
expect 'an else after a return is flagged in Go' 'serve.go:21 else after an early exit' "$output"
expect 'an unnamed literal is flagged in Go' 'serve.go:7 unnamed literal 7' "$output"

cat >"$temporary_root/lib.rs" <<'EOF'
pub fn size(values: &[u32]) -> u32 {
    if values.is_empty() {
        return 0;
    } else {
        values.iter().sum::<u32>() * 86400
    }
}

pub fn clean(values: &[u32]) -> u32 {
    let total: u32 = values.iter().sum();

    total
}
EOF
output="$(check_all lib.rs)"
expect 'an else after a return is flagged in Rust' 'lib.rs:4 else after an early exit' "$output"
expect 'an unnamed literal is flagged in Rust' 'lib.rs:5 unnamed literal 86400' "$output"
expect_absent 'clean Rust passes' 'lib.rs:(9|1[0-3]) ' "$output"

cat >"$temporary_root/Chain.php" <<'EOF'
<?php

function chain(bool $first, bool $second, array $items): string
{
    if ($first) {
        $label = 'first';
    } elseif ($second) {
        return 'second';
    } else {
        $label = 'other';
    }

    if ($first) {
        foreach ($items as $item) {
            return $item;
        }
    } else {
        $label = 'none';
    }

    return $label;
}
EOF
output="$(check_all Chain.php)"
expect_absent 'an else after a chain where only the last branch exits is silent' 'Chain.php:9 ' "$output"
expect_absent 'an else after a branch ending in a nested block is silent' 'Chain.php:17 ' "$output"

cat >"$temporary_root/chain.py" <<'EOF'
def chain(first, second):
    if first:
        label = "first"
    elif second:
        return "second"
    else:
        label = "other"

    if first:
        return "first"
    elif second:
        return "second"
    else:
        label = "none"

    return label
EOF
output="$(check_all chain.py)"
expect_absent 'an else after a Python chain where only the last branch exits is silent' 'chain.py:6 ' "$output"
expect 'an else after a Python chain where every branch exits is flagged' 'chain.py:13 else after an early exit' "$output"

cat >"$temporary_root/run.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${1:-}" ]]; then
  printf 'usage: run.sh <name>\n' >&2
  exit 1
else
  printf 'running %s\n' "$1"
fi
EOF
output="$(check_all run.sh)"
expect 'an else after an exit is flagged in shell' 'run.sh:7 else after an early exit' "$output"

check_relative() {
  local file="$1"

  (
    cd "$temporary_root"
    awk -v path="$file" '{ print path ":" NR }' "$file" >added-relative
    ADDED_LINES=added-relative python3 -I -B "$check" "$file" || true
  )
}

cat >"$temporary_root/price.go" <<'EOF'
package main

func price(items []int, express bool) int {
	total := 0
	for _, item := range items {
		if item > 0 {
			if express {
				if item > 10 {
					total += item * 37
				}
			}
		}
	}
	if total == 0 {
		return 0
	} else {
		return total
	}
}
EOF
output="$(check_relative price.go)"
expect 'a fourth level after a statement without a semicolon is flagged in Go' 'price.go:8 nested 4 control levels deep' "$output"
expect 'the else in the same Go sample is flagged' 'price.go:16 else after an early exit' "$output"
expect 'the literal in the same Go sample is flagged' 'price.go:9 unnamed literal 37' "$output"

cat >"$temporary_root/Price.php" <<'EOF'
<?php

function price(array $items, bool $express): int
{
    $total = 0;
    foreach ($items as $item) {
        if ($item > 0) {
            if ($express) {
                if ($item > 10) {
                    $total += $item * 37;
                }
            }
        }
    }

    return $total;
}
EOF
expect 'the same shape is flagged in PHP' 'Price.php:9 nested 4 control levels deep' "$(check_relative Price.php)"

cat >"$temporary_root/price.ts" <<'EOF'
export function price(items: number[], express: boolean): number {
  let total = 0
  for (const item of items) {
    if (item > 0) {
      if (express) {
        if (item > 10) {
          total += item * 37
        }
      }
    }
  }
  return total
}
EOF
expect 'the same shape is flagged in TypeScript without semicolons' 'price.ts:6 nested 4 control levels deep' "$(check_relative price.ts)"

cat >"$temporary_root/price.py" <<'EOF'
def price(items, express):
    total = 0
    for item in items:
        if item > 0:
            if express:
                if item > 10:
                    total += item * 37
    return total
EOF
expect 'the same shape is flagged in Python' 'price.py:6 nested 4 control levels deep' "$(check_relative price.py)"

cat >"$temporary_root/Wrapped.php" <<'EOF'
<?php

function wrapped(array $items): void
{
    foreach ($items as $item) {
        if (
            $item->ready
            && $item->paid
        ) {
            if ($item->late) {
                if ($item->flagged) {
                    $item->ship();
                }
            }
        }
    }
}
EOF
expect 'a header broken over lines still counts as a control level' 'Wrapped.php:11 nested 4 control levels deep' "$(check_relative Wrapped.php)"

printf 'package main\n\nfunc drain(items []int, left int) {\n\tleft--\n\tfor left > 0 {\n\t\tif left > 0 {\n\t\t\tif left > 1 {\n\t\t\t\tif left > 2 {\n\t\t\t\t\tleft--\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n' >"$temporary_root/drain.go"
expect 'a decrement before a loop does not hide it' 'drain.go:8 nested 4 control levels deep' "$(check_relative drain.go)"

mkdir -p "$temporary_root/tests"
printf '<?php\n\nit("returns ok", function () {\n    $this->get(route("home"))->assertStatus(200);\n});\n' >"$temporary_root/tests/HomeTest.php"
output="$(check_all tests/HomeTest.php)"
expect_absent 'a status code in a test is silent' 'HomeTest.php' "$output"

printf '{"retries": 5000}\n' >"$temporary_root/settings.json"
output="$(check_all settings.json)"
expect_absent 'a data file is silent' 'settings.json' "$output"

readonly constants_repository="$temporary_root/constants"
mkdir -p "$constants_repository"
git -C "$constants_repository" init -q
cat >"$constants_repository/limits.py" <<'EOF'
TIMEOUT_SECONDS = 30
RETRY_LIMIT = 3
SHARED_NAME = "limits"
EXPORTED_LIMIT = 9


def fetch() -> int:
    return TIMEOUT_SECONDS + RETRY_LIMIT


def retry() -> int:
    return RETRY_LIMIT + len(SHARED_NAME + SHARED_NAME)
EOF
cat >"$constants_repository/user.py" <<'EOF'
from limits import EXPORTED_LIMIT
EOF
cat >"$constants_repository/Order.php" <<'EOF'
<?php

class Order
{
    private const MAX_ITEMS = 10;
    private const CURRENCY = 'AUD';

    public function limit(): int
    {
        return self::MAX_ITEMS;
    }

    public function currency(): string
    {
        return self::CURRENCY . self::CURRENCY;
    }
}
EOF
cat >"$constants_repository/poll.ts" <<'EOF'
export const POLL_MS = 500;

export function poll(): number {
  return POLL_MS;
}
EOF
cat >"$constants_repository/outside.py" <<'EOF'
import functools

DEFAULT_TIMEOUT = 30
CACHE_SIZE = 128
BASE_DELAY = 2
DERIVED_DELAY = BASE_DELAY * 2
GREETING = "hello"
PUBLIC_LIMIT = 5
REGISTRY: list[str] = []
WRAPPED_DEFAULT = 7

__all__ = ["PUBLIC_LIMIT"]


@functools.lru_cache(CACHE_SIZE)
def fetch(timeout: int = DEFAULT_TIMEOUT) -> str:
    REGISTRY.append(f"{GREETING} there")

    return GREETING + str(DERIVED_DELAY)


def wrapped(
    limit: int = WRAPPED_DEFAULT,
) -> int:
    return limit
EOF
cat >"$constants_repository/Typed.php" <<'EOF'
<?php

#[Retry(self::RETRIES)]
class Typed
{
    private const int MAX_LINES = 10;
    private const int RETRIES = 3;
    private const int BASE_FEE = 2;
    private const int TOTAL_FEE = self::BASE_FEE * 2;
    private const ?string DEFAULT_LIMIT = '5';
    private ?string $limit = self::DEFAULT_LIMIT;

    public function limit(): int
    {
        return self::MAX_LINES + self::TOTAL_FEE;
    }
}
EOF
cat >"$constants_repository/local.ts" <<'EOF'
export const INTERVAL_MS = 500;
export const LABEL = "poll";
export const FOO = process.env.FOO ?? "x";
export const POLLER = new Poller(INTERVAL_MS);

export function poll(): string {
  const MAX_TRIES = 3;

  return `${LABEL} ${MAX_TRIES}` + LABEL.length;
}
EOF
cat >"$constants_repository/spread.ts" <<'EOF'
export const BASE_ITEMS = [1, 2];
export const MAX_AGE_MS = 1000;

export function first(): number[] {
  return [...BASE_ITEMS, 3];
}

export function second(): number {
  return BASE_ITEMS.length;
}

export const isExpired = (age: number): boolean => age > MAX_AGE_MS;
EOF
cat >"$constants_repository/routes.ts" <<'EOF'
export const TTL_MS = 5;
export const ROUTES = { home: () => 1, ttl: TTL_MS };
export const MAX_ROWS = 5;
export const select = (items: number[]) => items.filter((item) => item > 0).slice(0, MAX_ROWS);
EOF
cat >"$constants_repository/Cache.php" <<'EOF'
<?php

class Cache
{
    private const int DEFAULT_TTL = 60;
    private const int SHORT_TTL = 5;
    private const string CACHE_KEY = 'cache';
    private array $ttls = [self::CACHE_KEY => self::DEFAULT_TTL, 'other' => self::CACHE_KEY];

    public function short(): callable
    {
        return fn (): int => self::SHORT_TTL;
    }
}
EOF
cat >"$constants_repository/state.py" <<'EOF'
import heapq

QUEUE: list[int] = []
RETRY_COUNT = 3


def push(item: int) -> None:
    heapq.heappush(QUEUE, item)


def retry() -> int:
    # retries up to RETRY_COUNT times
    return RETRY_COUNT
EOF
git -C "$constants_repository" add -A
output="$(cd "$constants_repository" && check_all constants/routes.ts)"
expect_absent 'a constant beside an arrow in an object literal is silent' 'TTL_MS' "$output"
expect 'a constant used once after a nested arrow is flagged' 'routes.ts:3 constant MAX_ROWS is used once' "$output"
output="$(cd "$constants_repository" && check_all constants/Cache.php)"
expect_absent 'a constant used as an array value in a property default is silent in PHP' 'DEFAULT_TTL' "$output"
expect 'a constant used once inside a PHP arrow function is flagged' 'Cache.php:6 constant SHORT_TTL is used once' "$output"
output="$(cd "$constants_repository" && check_all constants/spread.ts)"
expect_absent 'a constant spread in one function and read in another is silent' 'spread.ts:1 ' "$output"
expect 'a constant used once inside an expression arrow function is flagged' 'spread.ts:2 constant MAX_AGE_MS is used once' "$output"
output="$(cd "$constants_repository" && check_all constants/state.py)"
expect_absent 'module state passed to a function that changes it is silent' 'QUEUE' "$output"
expect 'a comment naming the constant is not a use' 'state.py:4 constant RETRY_COUNT is used once' "$output"
output="$(cd "$constants_repository" && check_all constants/outside.py)"
expect_absent 'a constant used as a default argument is silent' 'DEFAULT_TIMEOUT' "$output"
expect_absent 'a constant used in a decorator is silent' 'CACHE_SIZE' "$output"
expect_absent 'a constant used by another constant is silent' 'outside.py:5 ' "$output"
expect 'a constant used once inside a function is flagged' 'outside.py:6 constant DERIVED_DELAY is used once' "$output"
expect_absent 'a constant used in an f-string and elsewhere is silent' 'GREETING' "$output"
expect_absent 'a constant listed in __all__ is silent' 'PUBLIC_LIMIT' "$output"
expect_absent 'module state a function changes is silent' 'REGISTRY' "$output"
expect_absent 'a default argument in a multi-line header is silent' 'WRAPPED_DEFAULT' "$output"
output="$(cd "$constants_repository" && check_all constants/Typed.php)"
expect 'a typed class constant used once is flagged in PHP' 'Typed.php:6 constant MAX_LINES is used once' "$output"
expect_absent 'a constant used in an attribute is silent in PHP' 'RETRIES' "$output"
expect_absent 'a constant used by another constant is silent in PHP' 'Typed.php:8 ' "$output"
expect_absent 'a constant used as a property default is silent in PHP' 'DEFAULT_LIMIT' "$output"
output="$(cd "$constants_repository" && check_all constants/local.ts)"
expect_absent 'a constant used in a top-level initialiser is silent' 'INTERVAL_MS' "$output"
expect_absent 'a constant used in a template literal and elsewhere is silent' 'LABEL' "$output"
expect_absent 'a same-named property access is not a use' 'FOO' "$output"
expect_absent 'a function-local const is silent' 'MAX_TRIES' "$output"
readonly outside_repository="$temporary_root/outside-repository"
mkdir -p "$outside_repository"
printf 'LIMIT = 3\n\n\ndef limit() -> int:\n    return LIMIT\n' >"$outside_repository/lib.py"
printf 'from lib import LIMIT\n' >"$outside_repository/user.py"
output="$(cd "$outside_repository" && check_all outside-repository/lib.py)"
expect_absent 'a constant outside a repository is silent' 'LIMIT' "$output"
readonly changed_repository="$temporary_root/changed"
mkdir -p "$changed_repository"
git -C "$changed_repository" init -q
printf 'TIMEOUT = 30\n\n\ndef wait() -> int:\n    return TIMEOUT\n' >"$changed_repository/wait.py"
git -C "$changed_repository" add -A
git -C "$changed_repository" -c user.name=test -c user.email=test@example.com commit -qm base
printf 'TIMEOUT = 60\n\n\ndef wait() -> int:\n    return TIMEOUT\n' >"$changed_repository/wait.py"
output="$(cd "$changed_repository" && check_lines changed/wait.py 1)"
expect_absent 'a changed value of an existing constant is silent' 'TIMEOUT' "$output"
git -C "$changed_repository" mv wait.py moved.py
printf 'TIMEOUT = 90\n\n\ndef wait() -> int:\n    return TIMEOUT\n' >"$changed_repository/moved.py"
output="$(cd "$changed_repository" && check_lines changed/moved.py 1)"
expect_absent 'an existing constant in a moved file is silent' 'TIMEOUT' "$output"
output="$(cd "$constants_repository" && check_all constants/limits.py)"
expect 'a module constant used once is flagged' 'limits.py:1 constant TIMEOUT_SECONDS is used once \(name it with a local variable where it is used\)' "$output"
expect_absent 'a constant used by two functions is silent' 'limits.py:2 ' "$output"
expect_absent 'a constant used twice in one place is silent' 'limits.py:3 ' "$output"
expect_absent 'a constant another file imports is silent' 'limits.py:4 ' "$output"
output="$(cd "$constants_repository" && check_all constants/Order.php)"
expect 'a class constant used once is flagged in PHP' 'Order.php:5 constant MAX_ITEMS is used once' "$output"
expect_absent 'a class constant used twice is silent in PHP' 'Order.php:6 ' "$output"
output="$(cd "$constants_repository" && check_all constants/poll.ts)"
expect 'a module constant used once is flagged in TypeScript' 'poll.ts:1 constant POLL_MS is used once' "$output"
output="$(cd "$constants_repository" && check_lines constants/limits.py 8)"
expect_absent 'an existing constant is only checked on its own new line' 'TIMEOUT_SECONDS' "$output"
output="$(check_all report.py)"
expect_absent 'the literal rule asks for a local variable, not a constant' 'or constant' "$output"

if ((failures > 0)); then
  exit 1
fi

printf 'structure-style-check tests passed\n'
