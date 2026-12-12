#!/usr/bin/env bash
# Author: Jean-Pierre Gassin (https://github.com/Jean-PierreGassin)

input=$(cat)

paint() {
    local style="$1" text="$2"
    printf '\033[%sm%s\033[0m' "${style}" "${text}"
}

readonly TEXT='38;2;205;214;244'
readonly SUBTLE='38;2;166;173;200'
readonly MUTED='38;2;108;112;134'
readonly TRACK='38;2;69;71;90'
readonly REPO='1;38;2;137;180;250'
readonly BRANCH='38;2;203;166;247'
readonly CALM='38;2;166;227;161'
readonly WATCH='38;2;249;226;175'
readonly SOON='38;2;250;179;135'
readonly URGENT='1;38;2;243;139;168'
readonly SYNC='38;2;137;220;235'

IFS=$'\x1f' read -r cwd model_name used ctx_size ctx_tokens total_cost effort <<< "$(jq -r '[
  (.workspace.current_dir // .cwd // ""),
  (.model.display_name // ""),
  (.context_window.used_percentage | if . != null then tostring else "" end),
  (.context_window.context_window_size | if . != null then tostring else "" end),
  (.context_window.current_usage
    | if type == "object" then [.input_tokens, .cache_creation_input_tokens, .cache_read_input_tokens] | map(. // 0) | add | tostring else "" end),
  (.cost.total_cost_usd | if . != null then tostring else "" end),
  (.effort.level // "")
] | join("\u001f")' <<< "${input}")"

separator=" $(paint "${MUTED}" '·') "
parts=()

BRANCH_NAME_LIMIT=36

git_here() {
    git -C "${cwd}" --no-optional-locks "$@" 2>/dev/null
}

location="$(paint "${REPO}" "${cwd/#${HOME}/~}")"
status_output="$(git_here status --porcelain --branch)"
if [[ -n "${status_output}" ]]; then
    branch_header="${status_output%%$'\n'*}"
    branch_header="${branch_header#\#\# }"
    branch="${branch_header%%...*}"
    branch="${branch%% *}"
    case "${branch_header}" in
        'HEAD (no branch)') branch="$(git_here rev-parse --short HEAD)" ;;
        'No commits yet on '*) branch="${branch_header#No commits yet on }" ;;
    esac

    conflicts=0
    changed=0
    if [[ "${status_output}" == *$'\n'* ]]; then
        while IFS= read -r status_line; do
            case "${status_line}" in
                DD*|AU*|UD*|UA*|DU*|AA*|UU*) conflicts=$(( conflicts + 1 )) ;;
                ?*) changed=$(( changed + 1 )) ;;
            esac
        done <<< "${status_output#*$'\n'}"
    fi

    ahead=0
    behind=0
    [[ "${branch_header}" =~ ahead\ ([0-9]+) ]] && ahead="${BASH_REMATCH[1]}"
    [[ "${branch_header}" =~ behind\ ([0-9]+) ]] && behind="${BASH_REMATCH[1]}"

    behind_main=0
    trunk=""
    for candidate in origin/main origin/master; do
        [[ "${candidate#origin/}" == "${branch}" ]] && break
        count="$(git_here rev-list --count "HEAD..${candidate}")"
        if [[ -n "${count}" ]]; then
            behind_main="${count}"
            trunk="${candidate#origin/}"
            break
        fi
    done

    state=()
    [[ "${conflicts}" -gt 0 ]] && state+=("$(paint "${URGENT}" "!${conflicts}")")
    [[ "${changed}" -gt 0 ]] && state+=("$(paint "${WATCH}" "+${changed}")")
    [[ "${ahead}" -gt 0 ]] && state+=("$(paint "${CALM}" "↑${ahead}")")
    [[ "${behind}" -gt 0 ]] && state+=("$(paint "${SYNC}" "↓${behind}")")
    [[ "${behind_main}" -gt 0 ]] && state+=("$(paint "${SOON}" "⇣${behind_main} ${trunk}")")
    [[ "${#state[@]}" -eq 0 ]] && state=("$(paint "${CALM}" '✓')")

    repo_paths="$(git_here rev-parse --path-format=absolute --git-common-dir --show-prefix)"
    repo_root="${repo_paths%%$'\n'*}"
    repo_root="${repo_root%/.git}"
    repo_name="${repo_root##*/}"
    if [[ "${repo_paths}" == *$'\n'* && -n "${repo_paths#*$'\n'}" ]]; then
        repo_name="${repo_name}/${repo_paths#*$'\n'}"
        repo_name="${repo_name%/}"
    fi

    if [[ "${#branch}" -gt "${BRANCH_NAME_LIMIT}" ]]; then
        branch="${branch:0:BRANCH_NAME_LIMIT}…"
    fi

    location="$(paint "${REPO}" "${repo_name}")  $(paint "${BRANCH}" "${branch}") ${state[*]}"
fi
parts+=("${location}")

CONTEXT_COMPACT_NOW_PERCENT=75
CONTEXT_COMPACT_SOON_PERCENT=40
CONTEXT_GREEN_TOKENS=400000
CONTEXT_WATCH_TOKENS=150000
CONTEXT_WATCH_PERCENT=25
CONTEXT_BAR_CELLS=12

if [[ -n "${used}" ]]; then
    used_int="${used%.*}"
    size_int=0
    tokens_int=0
    if [[ "${ctx_size}" =~ ^[0-9]+$ ]]; then
        size_int="${ctx_size}"
        tokens_int="$(awk -v u="${used}" -v s="${ctx_size}" 'BEGIN { printf "%d", u * s / 100 + 0.5 }')"
    fi
    if [[ "${ctx_tokens}" =~ ^[0-9]+$ ]]; then
        tokens_int="${ctx_tokens}"
        if [[ "${size_int}" -gt 0 ]]; then
            used_int=$(( (tokens_int * 100 + size_int / 2) / size_int ))
        fi
    fi

    note=""
    if [[ "${size_int}" -ge "${CONTEXT_GREEN_TOKENS}" && "${tokens_int}" -le "${CONTEXT_GREEN_TOKENS}" ]]; then
        colour="${CALM}"
    elif [[ "${used_int}" -ge "${CONTEXT_COMPACT_NOW_PERCENT}" ]]; then
        colour="${URGENT}"
        note=" $(paint "${URGENT}" 'compact')"
    elif [[ "${used_int}" -ge "${CONTEXT_COMPACT_SOON_PERCENT}" ]]; then
        colour="${SOON}"
    elif [[ "${tokens_int}" -ge "${CONTEXT_WATCH_TOKENS}" || "${used_int}" -ge "${CONTEXT_WATCH_PERCENT}" ]]; then
        colour="${WATCH}"
    else
        colour="${CALM}"
    fi

    filled=$(( used_int * CONTEXT_BAR_CELLS / 100 ))
    [[ "${filled}" -gt "${CONTEXT_BAR_CELLS}" ]] && filled="${CONTEXT_BAR_CELLS}"
    bar_filled="$(printf '%*s' "${filled}" '')"
    bar_empty="$(printf '%*s' "$(( CONTEXT_BAR_CELLS - filled ))" '')"
    parts+=("$(paint "${colour}" "${bar_filled// /━}")$(paint "${TRACK}" "${bar_empty// /─}") $(paint "${colour}" "${used_int}%")${note}")
fi

if [[ -n "${total_cost}" ]]; then
    parts+=("$(paint "${TEXT}" "$(awk -v c="${total_cost}" 'BEGIN { if (c + 0 < 0.01) printf "<$0.01"; else printf "$%.2f", c + 0 }')")")
fi

if [[ -n "${model_name}" ]]; then
    model="$(paint "${SUBTLE}" "${model_name}")"
    [[ -n "${effort}" ]] && model="${model} $(paint "${MUTED}" "${effort}")"
    parts+=("${model}")
fi

line="${parts[0]}"
for part in "${parts[@]:1}"; do
    line="${line}${separator}${part}"
done
printf '%s\n' "${line}"
