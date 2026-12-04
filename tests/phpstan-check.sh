#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-phpstan-check-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly check="$repository_root/resources/payload/.agents/checks/phpstan/check.py"
readonly project="$temporary_root/project"
export XDG_CACHE_HOME="$temporary_root/cache"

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

mkdir -p "$project/app/Models" "$project/vendor/bin"
git -C "$project" init -q
printf 'parameters:\n    level: 4\n' >"$project/phpstan.neon"
git -C "$project" add phpstan.neon
git -C "$project" -c user.name=test -c user.email=test@example.com commit -q -m base
printf '<?php\n\nfinal class Ticket\n{\n    public function incrementSold(): void\n    {\n    }\n}\n' >"$project/app/Models/Ticket.php"

cat >"$project/vendor/bin/phpstan" <<'EOF'
#!/usr/bin/env bash
configuration=""

while (($# > 0)); do
  if [[ "$1" == "-c" ]]; then
    configuration="$2"
  fi

  shift
done

cp "$configuration" "$(dirname "$0")/../../used.neon"
file="$PWD/app/Models/Ticket.php"
printf '{"totals":{"errors":0,"file_errors":2},"files":{"%s":{"errors":2,"messages":[{"message":"Counter method Ticket::incrementSold() on a model.","line":5,"identifier":"personal.modelCounterMethod"},{"message":"A project finding.","line":3,"identifier":"method.notFound"}]}},"errors":[]}' "$file"
EOF
chmod +x "$project/vendor/bin/phpstan"

status=0
output="$(cd "$project" && python3 -I "$check" app/Models/Ticket.php)" || status=$?
expect 'a bundled rule finding is reported' 'app/Models/Ticket.php:5 Counter method' "$output"
expect_absent 'the project'"'"'s own findings are left to its own checks' 'A project finding' "$output"
expect 'findings exit 1' '^1$' "$status"
expect 'the project configuration is included' 'phpstan\.neon' "$(cat "$project/used.neon")"
expect 'the bundled rules are registered' 'NoCounterMethodsOnModelsRule' "$(cat "$project/used.neon")"

output="$(cd "$project" && python3 -I "$check" tests/TicketTest.php resources/views/page.blade.php)"
expect 'files outside app are skipped' '^$' "$output"

rm "$project/vendor/bin/phpstan"
status=0
output="$(cd "$project" && python3 -I "$check" app/Models/Ticket.php)" || status=$?
expect 'a project without PHPStan is skipped silently' '^$' "$output"
expect 'a project without PHPStan exits 0' '^0$' "$status"

if ((failures > 0)); then
  exit 1
fi

printf 'phpstan-check tests passed\n'
