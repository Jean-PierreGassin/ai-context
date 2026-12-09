#!/usr/bin/env bash
# shellcheck disable=SC2016 # commands under test hold literal shell expansions
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-release-gate-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hooks="$repository_root/resources/payload/.agents/hooks"
readonly hook="$hooks/release-gate.sh"
readonly crashing="$temporary_root/crashing-hooks"
readonly python_stub="$temporary_root/python-stub"
readonly failing_python="$temporary_root/failing-python"
readonly skill="$temporary_root/home/.agents/skills/watch-pr"
readonly project="$temporary_root/project"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_STATE_HOME="$temporary_root/state"
export XDG_CACHE_HOME="$temporary_root/cache"

mkdir -p "$XDG_CONFIG_HOME/agents" "$python_stub" "$failing_python" "$skill/scripts" "$project/scripts"
printf '# owner/repo provider approve=<job> [never=<job>...]\nexample/app circleci approve=deploy never=deploy-staging\n' >"$XDG_CONFIG_HOME/agents/release"
printf '#!/bin/sh\necho python-started\n' >"$python_stub/python3"
printf '#!/bin/sh\nexit 1\n' >"$failing_python/python3"
chmod +x "$python_stub/python3" "$failing_python/python3"
cp -R "$hooks" "$crashing"
printf 'def main(arguments):\n    raise KeyError("missing")\n' >"$crashing/agent_hooks/release_gate.py"

failures=0

expect() {
  local label="$1" expected="$2" actual="$3"

  if [[ "$actual" == "$expected" ]]; then
    return
  fi

  printf 'FAIL %s:\n  expected %s\n  got      %s\n' "$label" "$expected" "$actual" >&2
  failures=$((failures + 1))
}

expect_match() {
  local label="$1" pattern="$2" actual="$3"

  if [[ "$actual" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s:\n  expected to match %s\n  got %s\n' "$label" "$pattern" "$actual" >&2
  failures=$((failures + 1))
}

run_with() {
  local hook_script="$1" command="$2" cwd="${3:-$project}"
  jq -nc --arg command "$command" --arg cwd "$cwd" \
    '{session_id: "session", cwd: $cwd, hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $command}}' \
    | sh "$hook_script"
}

run() {
  run_with "$hook" "$@"
}

decision() {
  run "$@" | jq -rs '.[0].hookSpecificOutput.permissionDecision // "none"'
}

reason() {
  run "$@" | jq -r '.hookSpecificOutput.permissionDecisionReason'
}

readonly script="python3 scripts/release.py example/app 0123abc"

expect 'running the release script asks' ask "$(decision "$script" "$skill")"
expect 'the ask names the repository, commit and job' \
  'Production release of example/app at 0123abc: approves the CircleCI job deploy, then follows its deploy jobs. A merge approval is not a release approval, so the user decides.' \
  "$(reason "$script" "$skill")"
expect 'the script by absolute path asks' ask "$(decision "python3 -B $skill/scripts/release.py example/app 0123abc --interval 5")"
expect 'the script after cd asks' ask "$(decision "cd $skill && python3 scripts/release.py example/app 0123abc")"
expect 'the script run directly asks' ask "$(decision "$skill/scripts/release.py example/app 0123abc")"
expect 'the script inside sh -c asks' ask "$(decision "sh -c 'python3 $skill/scripts/release.py example/app 0123abc'")"
expect 'the script behind env asks' ask "$(decision "env FOO=1 python3 $skill/scripts/release.py example/app 0123abc")"
expect 'the script after another command asks' ask "$(decision "gh pr view 3 && python3 $skill/scripts/release.py example/app 0123abc")"
expect 'the script from an unresolvable folder asks' ask "$(decision 'cd "$(mktemp -d)" && python3 scripts/release.py example/app 0123abc')"
expect_match 'a repository without a settings line still asks and says the script refuses' \
  'example/unlisted at 0123abc.*no line for example/unlisted in .*/agents/release, so the script will refuse' \
  "$(reason "python3 scripts/release.py example/unlisted 0123abc" "$skill")"
expect 'another release.py is left alone' none "$(decision "python3 scripts/release.py 1.2.0")"
expect 'reading the script is left alone' none "$(decision "cat scripts/release.py" "$skill")"

readonly denial='Approve production releases with the watch-pr skill'"'"'s scripts/release.py, which asks the user first; never call CircleCI approval endpoints or use the browser.'
readonly approve_v2='https://circleci.com/api/v2/workflow/1111/approve/2222'
expect 'circleci api on an approve path is denied' deny "$(decision 'circleci api api/v2/workflow/1111/approve/2222 -X POST')"
expect 'the denial points at the release script' "$denial" "$(reason 'circleci api api/v2/workflow/1111/approve/2222 -X POST')"
expect 'circleci api with the method first is denied' deny "$(decision 'circleci api -X POST "api/v2/workflow/$WORKFLOW/approve/$REQUEST"')"
expect 'circleci api with global flags is denied' deny "$(decision 'circleci --debug api -f x=1 api/v2/workflow/1111/approve/2222')"
expect 'circleci api on an approve path ending the URL is denied' deny "$(decision 'circleci api api/v1.1/project/gh/example/app/42/approve -X POST')"
expect 'curl to the v2 approve endpoint is denied' deny "$(decision "curl -X POST $approve_v2 -H 'Circle-Token: x'")"
expect 'curl with --url is denied' deny "$(decision "curl --request POST --url '$approve_v2'")"
expect 'curl with --url= is denied' deny "$(decision "curl --url=$approve_v2")"
expect 'curl to the v1.1 approve endpoint is denied' deny "$(decision 'curl -X POST https://circleci.com/api/v1.1/project/gh/example/app/42/approve')"
expect 'curl to an app host is denied' deny "$(decision 'curl -X POST https://app.CircleCI.com/api/v2/workflow/1111/approve/2222')"
expect 'wget to the approve endpoint is denied' deny "$(decision "wget --method=POST $approve_v2")"
expect 'a quoted split endpoint is denied' deny "$(decision 'curl -X POST "https://circleci.com/api/v2/workflow/1111/"'"'"'approve'"'"'/2222')"
expect 'an escaped endpoint is denied' deny "$(decision 'curl -X POST https://circleci.com/api/v2/workflow/1111/appr\ove/2222')"
expect 'an endpoint held in a variable is denied' deny "$(decision "url=$approve_v2; curl -X POST \"\$url\"")"
expect 'an endpoint built from variables is denied' deny "$(decision 'host=circleci.com; step=approve; curl -X POST "https://$host/api/v2/workflow/1111/$step/2222"')"
expect 'an approval after another command is denied' deny "$(decision "gh pr view 3 && curl -X POST $approve_v2")"
expect 'an approval inside sh -c is denied' deny "$(decision "sh -c 'curl -X POST $approve_v2'")"
expect 'an approval inside bash -lc is denied' deny "$(decision "bash -lc \"circleci api api/v2/workflow/1111/approve/2222\"")"
expect 'an approval behind env is denied' deny "$(decision "env CIRCLECI_CLI_HOST=x circleci api api/v2/workflow/1111/approve/2222")"
expect 'an approval behind timeout is denied' deny "$(decision "timeout 30 curl -X POST $approve_v2")"
expect 'an approval next to the release script is denied' deny "$(decision "python3 $skill/scripts/release.py example/app 0123abc; curl -X POST $approve_v2")"

expect 'reading a workflow is left alone' none "$(decision 'circleci api api/v2/workflow/1111/job')"
expect 'curl to another CircleCI endpoint is left alone' none "$(decision 'curl https://circleci.com/api/v2/workflow/1111')"
expect 'curl to another approve endpoint is left alone' none "$(decision 'curl -X POST https://example.com/approve/2')"
expect 'a commit message about approving is left alone' none "$(decision 'git commit -m "approve the plan"')"
expect 'other commands are left alone' none "$(decision 'ls -la')"

expect 'python is not started for other commands' '' "$(PATH="$python_stub:$PATH" run 'git status')"
expect 'python is not started when only the folder says release.py' '' "$(PATH="$python_stub:$PATH" run 'ls' "$temporary_root/release.py")"
expect 'python is started for the release script' python-started "$(PATH="$python_stub:$PATH" run "$script" "$skill")"
expect 'python is started for an escaped approval' python-started "$(PATH="$python_stub:$PATH" run 'curl https://circle\ci.com/x/appr\ove/y')"
expect 'python is started for a quoted approval' python-started "$(PATH="$python_stub:$PATH" run "curl https://circleci.com/x/'appr'ove/y")"

expect 'a hook that cannot start python asks' ask "$(PATH="$failing_python:$PATH" decision "$script" "$skill")"
expect_match 'the ask says the guard could not run' 'could not check this command' "$(PATH="$failing_python:$PATH" reason "$script" "$skill")"
expect 'a crashing hook asks' ask "$(run_with "$crashing/release-gate.sh" "$script" "$skill" | jq -r '.hookSpecificOutput.permissionDecision')"
expect_match 'a crash names its error' 'could not check this command \(KeyError\)' \
  "$(run_with "$crashing/release-gate.sh" "$script" "$skill" | jq -r '.hookSpecificOutput.permissionDecisionReason')"
expect 'a crash on a raw approval still asks' ask "$(run_with "$crashing/release-gate.sh" "curl -X POST $approve_v2" | jq -r '.hookSpecificOutput.permissionDecision')"

if ((failures > 0)); then
  exit 1
fi

printf 'release-gate tests passed\n'
