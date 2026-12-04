#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
readonly statusline="$repository_root/resources/payload/.claude/statusline.sh"
readonly bold_green=$'\033[1;38;2;80;250;123m'

failures=0

render() {
  local used="$1" size="$2" total_input="${3:-0}"

  printf '{"session_id":"s","cwd":"/","model":{"display_name":"Opus"},"context_window":{"used_percentage":%s,"context_window_size":%s,"total_input_tokens":%s}}' \
    "$used" "$size" "$total_input" | bash "$statusline"
}

expect_green() {
  local label="$1" green="$2" output="$3"
  local is_green=false

  if [[ "$output" == *"${bold_green}ctx "* ]]; then
    is_green=true
  fi

  if [[ "$is_green" == "$green" ]]; then
    return
  fi

  printf 'FAIL %s: expected green=%s, got %q\n' "$label" "$green" "$output" >&2
  failures=$((failures + 1))
}

expect_green '1M window at 400k tokens' true "$(render 40 1000000 2000000)"
expect_green '1M window at 250k tokens' true "$(render 25 1000000 2000000)"
expect_green '1M window just over 400k tokens' false "$(render 40.1 1000000)"
expect_green '1M window at 750k tokens' false "$(render 75 1000000)"
expect_green '200k window at 150k tokens' false "$(render 75 200000)"
expect_green '200k window at 60k tokens' false "$(render 30 200000)"
expect_green '200k window at 20k tokens' true "$(render 10 200000)"

render_compacting() {
  local used="$1" tokens="$2"

  printf '{"session_id":"s","cwd":"/","model":{"display_name":"Opus"},"context_window":{"used_percentage":%s,"context_window_size":1000000,"current_usage":{"input_tokens":%s,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}' \
    "$used" "$tokens" | bash "$statusline"
}

expect_shown() {
  local label="$1" expected="$2" output="$3"
  local plain

  plain="$(printf '%s' "$output" | sed $'s/\033\\[[0-9;]*m//g')"
  if [[ "$plain" == *"$expected"* ]]; then
    return
  fi

  printf 'FAIL %s: expected %q in %q\n' "$label" "$expected" "$plain" >&2
  failures=$((failures + 1))
}

expect_green '400k auto-compact window at 200k tokens' true "$(render_compacting 50 200000)"
expect_shown '400k auto-compact window at 200k tokens' 'ctx 20%/1000k [####----------------]' "$(render_compacting 50 200000)"
expect_green '400k auto-compact window at 380k tokens' true "$(render_compacting 95 380000)"
expect_shown '400k auto-compact window at 380k tokens' 'ctx 38%/1000k [#######-------------]' "$(render_compacting 95 380000)"
expect_green '400k auto-compact window at 450k tokens' false "$(render_compacting 100 450000)"
expect_shown '400k auto-compact window at 450k tokens' 'ctx 45%/1000k [#########-----------]' "$(render_compacting 100 450000)"

no_window_size="$(printf '{"session_id":"s","cwd":"/","model":{"display_name":"Opus"},"context_window":{"used_percentage":30,"current_usage":{"input_tokens":60000,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}' | bash "$statusline")"
expect_shown 'current usage without a window size' 'ctx 30% [######--------------]' "$no_window_size"

no_context="$(printf '{"cwd":"/","model":{"display_name":"Opus"}}' | bash "$statusline")"
if [[ "$no_context" == *'ctx '* ]]; then
  printf 'FAIL no used_percentage: got %q\n' "$no_context" >&2
  failures=$((failures + 1))
fi

if [[ "$failures" -gt 0 ]]; then
  exit 1
fi

printf 'statusline tests passed\n'
