#!/usr/bin/env bash
set -euo pipefail

input=$(cat)

paint() { printf '\033[%sm%s\033[0m' "$1" "$2"; }

TEXT='38;2;205;214;244'
SUBTLE='38;2;166;173;200'
MUTED='38;2;108;112;134'
TRACK='38;2;69;71;90'
REPO='1;38;2;137;180;250'
BRANCH='38;2;203;166;247'
CALM='38;2;166;227;161'
WATCH='38;2;249;226;175'
SOON='38;2;250;179;135'
URGENT='1;38;2;243;139;168'
SYNC='38;2;137;220;235'

IFS=$'\x1f' read -r cwd model_name used ctx_size ctx_tokens total_cost effort <<< "$(jq -r '[
  (.workspace.current_dir // .cwd // ""),
  (.model.display_name // ""),
  (.context_window.used_percentage // "" | tostring),
  (.context_window.context_window_size // "" | tostring),
  (.context_window.current_usage
    | if type == "object" then [.input_tokens, .cache_creation_input_tokens, .cache_read_input_tokens] | map(. // 0) | add | tostring else "" end),
  (.cost.total_cost_usd // "" | tostring),
  (.effort.level // "")
] | join("\u001f")' <<< "$input")"

separator=" $(paint "$MUTED" '·') "
parts=()

git_here() { git -C "$cwd" --no-optional-locks "$@" 2>/dev/null || true; }

location="$(paint "$REPO" "${cwd/#$HOME/~}")"
status_output="$(git_here status --porcelain --branch)"
if [[ -n "$status_output" ]]; then
    branch_header="${status_output%%$'\n'*}"
    branch_header="${branch_header#\#\# }"
    branch="${branch_header%%...*}"
    branch="${branch%% *}"
    case "$branch_header" in
        'HEAD (no branch)') branch="$(git_here rev-parse --short HEAD)" ;;
        'No commits yet on '*) branch="${branch_header#No commits yet on }" ;;
    esac

    conflicts="$(grep -cE '^(DD|AU|UD|UA|DU|AA|UU)' <<< "$status_output" || true)"
    changed=$(( $(grep -c '^[^#]' <<< "$status_output" || true) - conflicts ))
    ahead=0 behind=0 behind_main=0 trunk=""
    [[ "$branch_header" =~ ahead\ ([0-9]+) ]] && ahead="${BASH_REMATCH[1]}"
    [[ "$branch_header" =~ behind\ ([0-9]+) ]] && behind="${BASH_REMATCH[1]}"

    for candidate in origin/main origin/master; do
        [[ "${candidate#origin/}" == "$branch" ]] && break
        count="$(git_here rev-list --count "HEAD..$candidate")"
        [[ -n "$count" ]] && behind_main="$count" trunk="${candidate#origin/}" && break
    done

    state=()
    [[ "$conflicts" -gt 0 ]] && state+=("$(paint "$URGENT" "!$conflicts")")
    [[ "$changed" -gt 0 ]] && state+=("$(paint "$WATCH" "+$changed")")
    [[ "$ahead" -gt 0 ]] && state+=("$(paint "$CALM" "↑$ahead")")
    [[ "$behind" -gt 0 ]] && state+=("$(paint "$SYNC" "↓$behind")")
    [[ "$behind_main" -gt 0 ]] && state+=("$(paint "$SOON" "⇣$behind_main $trunk")")
    [[ "${#state[@]}" -eq 0 ]] && state=("$(paint "$CALM" '✓')")

    repo_paths="$(git_here rev-parse --path-format=absolute --git-common-dir --show-prefix)"
    repo_root="${repo_paths%%$'\n'*}"
    repo_root="${repo_root%/.git}"
    repo_name="${repo_root##*/}"
    if [[ "$repo_paths" == *$'\n'* && -n "${repo_paths#*$'\n'}" ]]; then
        repo_name="$repo_name/${repo_paths#*$'\n'}"
        repo_name="${repo_name%/}"
    fi

    [[ "${#branch}" -gt 36 ]] && branch="${branch:0:36}…"
    location="$(paint "$REPO" "$repo_name")  $(paint "$BRANCH" "$branch") ${state[*]}"
fi
parts+=("$location")

if [[ -n "$used" ]]; then
    used_int="${used%.*}" size_int=0 tokens_int=0
    if [[ "$ctx_size" =~ ^[0-9]+$ ]]; then
        size_int="$ctx_size"
        tokens_int="$(awk -v u="$used" -v s="$ctx_size" 'BEGIN { printf "%d", u * s / 100 + 0.5 }')"
    fi
    if [[ "$ctx_tokens" =~ ^[0-9]+$ ]]; then
        tokens_int="$ctx_tokens"
        [[ "$size_int" -gt 0 ]] && used_int=$(( (tokens_int * 100 + size_int / 2) / size_int ))
    fi

    note="" colour="$CALM"
    if [[ "$size_int" -ge 400000 && "$tokens_int" -le 400000 ]]; then :
    elif [[ "$used_int" -ge 75 ]]; then
        colour="$URGENT" note=" $(paint "$URGENT" 'compact')"
    elif [[ "$used_int" -ge 40 ]]; then
        colour="$SOON"
    elif [[ "$tokens_int" -ge 150000 || "$used_int" -ge 25 ]]; then
        colour="$WATCH"
    fi

    filled=$(( used_int * 12 / 100 ))
    [[ "$filled" -gt 12 ]] && filled=12
    bar_filled="$(printf '%*s' "$filled" '')"
    bar_empty="$(printf '%*s' "$(( 12 - filled ))" '')"
    parts+=("$(paint "$colour" "${bar_filled// /━}")$(paint "$TRACK" "${bar_empty// /─}") $(paint "$colour" "$used_int%")$note")
fi

[[ -n "$total_cost" ]] &&
    parts+=("$(paint "$TEXT" "$(awk -v c="$total_cost" 'BEGIN { if (c + 0 < 0.01) printf "<$0.01"; else printf "$%.2f", c + 0 }')")")
[[ -n "$model_name" ]] &&
    parts+=("$(paint "$SUBTLE" "$model_name")${effort:+ $(paint "$MUTED" "$effort")}")

line="$(printf "$separator%s" "${parts[@]}")"
printf '%s\n' "${line#"$separator"}"
