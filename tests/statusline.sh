#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
readonly statusline="$repository_root/resources/payload/.claude/statusline.sh"
readonly calm=$'\033[38;2;166;227;161m'
readonly urgent=$'\033[1;38;2;243;139;168m'

failures=0

fail() {
  printf 'FAIL %s\n' "$1" >&2
  failures=$((failures + 1))
}

plain() {
  printf '%s' "$1" | sed $'s/\033\\[[0-9;]*m//g'
}

render() {
  local used="$1" size="$2" total_input="${3:-0}"

  printf '{"session_id":"s","cwd":"/","model":{"display_name":"Opus"},"context_window":{"used_percentage":%s,"context_window_size":%s,"total_input_tokens":%s}}' \
    "$used" "$size" "$total_input" | bash "$statusline"
}

render_compacting() {
  local used="$1" tokens="$2"

  printf '{"session_id":"s","cwd":"/","model":{"display_name":"Opus"},"context_window":{"used_percentage":%s,"context_window_size":1000000,"current_usage":{"input_tokens":%s,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}' \
    "$used" "$tokens" | bash "$statusline"
}

expect_green() {
  local label="$1" green="$2" output="$3"
  local is_green=false

  if [[ "$output" == *"$calm"[0-9]* ]]; then
    is_green=true
  fi

  if [[ "$is_green" != "$green" ]]; then
    fail "$label: expected green=$green, got $(printf '%q' "$output")"
  fi
}

expect_shown() {
  local label="$1" expected="$2" output="$3"
  local text

  text="$(plain "$output")"
  if [[ "$text" != *"$expected"* ]]; then
    fail "$label: expected $(printf '%q' "$expected") in $(printf '%q' "$text")"
  fi
}

expect_hidden() {
  local label="$1" unexpected="$2" output="$3"
  local text

  text="$(plain "$output")"
  if [[ "$text" == *"$unexpected"* ]]; then
    fail "$label: did not expect $(printf '%q' "$unexpected") in $(printf '%q' "$text")"
  fi
}

expect_green '1M window at 400k tokens' true "$(render 40 1000000 2000000)"
expect_green '1M window at 250k tokens' true "$(render 25 1000000 2000000)"
expect_green '1M window just over 400k tokens' false "$(render 40.1 1000000)"
expect_green '1M window at 750k tokens' false "$(render 75 1000000)"
expect_green '200k window at 150k tokens' false "$(render 75 200000)"
expect_green '200k window at 60k tokens' false "$(render 30 200000)"
expect_green '200k window at 20k tokens' true "$(render 10 200000)"

expect_green '400k auto-compact window at 200k tokens' true "$(render_compacting 50 200000)"
expect_shown '400k auto-compact window at 200k tokens' '━━────────── 20%' "$(render_compacting 50 200000)"
expect_green '400k auto-compact window at 380k tokens' true "$(render_compacting 95 380000)"
expect_shown '400k auto-compact window at 380k tokens' '━━━━──────── 38%' "$(render_compacting 95 380000)"
expect_green '400k auto-compact window at 450k tokens' false "$(render_compacting 100 450000)"
expect_shown '400k auto-compact window at 450k tokens' '━━━━━─────── 45%' "$(render_compacting 100 450000)"

full="$(render 80 200000)"
if [[ "$full" != *"$urgent"* ]]; then
  fail "80% of a 200k window: expected the urgent colour, got $(printf '%q' "$full")"
fi
expect_shown '80% of a 200k window' '80% compact' "$full"
expect_hidden '30% of a 200k window' 'compact' "$(render 30 200000)"

no_window_size="$(printf '{"session_id":"s","cwd":"/","model":{"display_name":"Opus"},"context_window":{"used_percentage":30,"current_usage":{"input_tokens":60000,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}' | bash "$statusline")"
expect_shown 'current usage without a window size' '━━━───────── 30%' "$no_window_size"

no_context="$(printf '{"cwd":"/","model":{"display_name":"Opus"}}' | bash "$statusline")"
expect_hidden 'no used_percentage' '%' "$no_context"
expect_shown 'no used_percentage' 'Opus' "$no_context"

costly="$(printf '{"cwd":"/","model":{"display_name":"Opus 5.5"},"effort":{"level":"high"},"cost":{"total_cost_usd":4.123}}' | bash "$statusline")"
expect_shown 'cost and effort' "\$4.12" "$costly"
expect_shown 'cost and effort' 'Opus 5.5 high' "$costly"
expect_hidden 'cost and effort' 'session cost' "$costly"

scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
git -C "$scratch" init -q -b main origin
git -C "$scratch/origin" -c user.name=t -c user.email=t@t commit -q --allow-empty -m one
git clone -q "$scratch/origin" "$scratch/repo"
git -C "$scratch/origin" -c user.name=t -c user.email=t@t commit -q --allow-empty -m two
git -C "$scratch/repo" fetch -q
git -C "$scratch/repo" checkout -q -b feature/lean
git -C "$scratch/repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m three
printf 'x\n' >"$scratch/repo/new.txt"

in_repo="$(printf '{"cwd":"%s","model":{"display_name":"Opus"}}' "$scratch/repo" | bash "$statusline")"
expect_shown 'git repository' 'repo  feature/lean' "$in_repo"
expect_shown 'git repository' '+1' "$in_repo"
expect_shown 'git repository' '⇣1 main' "$in_repo"
expect_hidden 'git repository' 'changed' "$in_repo"
if [[ "$in_repo" == *$'\n'* ]]; then
  fail "expected one line, got $(printf '%q' "$in_repo")"
fi

rm -f -- "$scratch/repo/new.txt"
git -C "$scratch/repo" checkout -q main
git -C "$scratch/repo" merge -q --ff-only origin/main
clean="$(printf '{"cwd":"%s","model":{"display_name":"Opus"}}' "$scratch/repo" | bash "$statusline")"
expect_shown 'clean repository' 'repo  main ✓' "$clean"

if [[ "$failures" -gt 0 ]]; then
  exit 1
fi

printf 'statusline tests passed\n'
