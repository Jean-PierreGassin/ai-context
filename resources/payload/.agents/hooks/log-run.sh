#!/bin/sh

mark_seen() {
  mark_seen_directory="${XDG_STATE_HOME:-$HOME/.local/state}/agents/hook-health/seen"
  [ -d "$mark_seen_directory" ] || mkdir -p "$mark_seen_directory" 2>/dev/null || return 0
  : >"$mark_seen_directory/$1" 2>/dev/null
  return 0
}

log_run() {
  log_run_input="$3"
  log_run_directory="${XDG_STATE_HOME:-$HOME/.local/state}/agents/hook-health"
  log_run_extra=

  log_run_session=
  log_run_cwd=
  log_run_fields="$(printf '%s' "$log_run_input" | grep -o -E '"(session_id|cwd)": ?"[^"\\]*"' 2>/dev/null)"

  while IFS= read -r log_run_field; do
    log_run_value="${log_run_field#\"*\":}"
    log_run_value="${log_run_value# }"
    log_run_value="${log_run_value#\"}"
    log_run_value="${log_run_value%\"}"

    case "$log_run_field" in
      \"session_id\"*) [ -n "$log_run_session" ] || log_run_session="$log_run_value" ;;
      \"cwd\"*) [ -n "$log_run_cwd" ] || log_run_cwd="$log_run_value" ;;
    esac
  done <<EOF
$log_run_fields
EOF

  case "$log_run_session" in
    *[!A-Za-z0-9_-]*) log_run_session= ;;
  esac

  if [ -n "${CLAUDE_PROJECT_DIR:-}" ] || [ -z "$log_run_cwd" ]; then
    log_run_repository="${CLAUDE_PROJECT_DIR:-$PWD}"
    case "$log_run_repository" in
      *[\\\"]*) log_run_repository="$(printf '%s' "$log_run_repository" | sed 's/[\\"]/\\&/g')" ;;
    esac
  else
    log_run_repository="$log_run_cwd"
  fi

  [ -z "${4:-}" ] || log_run_extra="$log_run_extra,\"duration_ms\":$4"
  [ -z "${5:-}" ] || log_run_extra="$log_run_extra,\"error\":\"$5\""

  [ -d "$log_run_directory" ] || mkdir -p "$log_run_directory" 2>/dev/null || return 0

  printf '{"time":"%s","hook":"%s","session":"%s","repository":"%s","outcome":"%s"%s}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$log_run_session" "$log_run_repository" "$2" "$log_run_extra" \
    >>"$log_run_directory/runs.jsonl" 2>/dev/null
  return 0
}
