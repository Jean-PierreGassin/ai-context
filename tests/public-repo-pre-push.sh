#!/usr/bin/env bash
set -euo pipefail

unset CDPATH
repository_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repository_root
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/ai-context-public-repo-pre-push-test.XXXXXX")"
readonly temporary_root
trap 'rm -rf "$temporary_root"' EXIT

readonly hook="$repository_root/resources/payload/.agents/hooks/public-repo-guard.sh"
readonly remote="$temporary_root/remote.git"
readonly project="$temporary_root/project"
readonly other="$temporary_root/other"
readonly stub_bin="$temporary_root/stub-bin"
readonly hooks_directory="$temporary_root/hooks"
export XDG_CONFIG_HOME="$temporary_root/config"
export XDG_CACHE_HOME="$temporary_root/cache"
export XDG_STATE_HOME="$temporary_root/state"
export GIT_CONFIG_GLOBAL="$temporary_root/gitconfig"
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.com
export PATH="$stub_bin:$PATH"
readonly denylist="$XDG_CONFIG_HOME/agents/public-denylist"
readonly public_url=https://github.com/example/open-tool.git
readonly private_url=https://github.com/example/closed-tool.git

mkdir -p "$stub_bin" "$hooks_directory" "$XDG_CONFIG_HOME/agents"
: >"$GIT_CONFIG_GLOBAL"

cat >"$denylist" <<'EOF'
# synthetic terms
acme
\bACME-[0-9]+\b
wile\s+coyote
road runner
EOF

cat >"$stub_bin/gh" <<'EOF'
#!/usr/bin/env bash
case "$1 $2 $3" in
  'repo view example/open-tool') printf 'PUBLIC\n' ;;
  'repo view example/closed-tool') printf 'PRIVATE\n' ;;
  *) exit 1 ;;
esac
EOF
chmod +x "$stub_bin/gh"

cat >"$hooks_directory/pre-push" <<EOF
#!/bin/sh
exec sh "$hook" pre-push "\$@"
EOF
chmod +x "$hooks_directory/pre-push"

git init -q --bare -b main "$remote"
git init -q -b main "$project"
git config --global url."$remote".insteadOf "$public_url"
git config --global url."$remote".pushInsteadOf "$private_url"
printf 'hello\nacme legacy line\n' >"$project/README.md"
printf 'one\n' >"$project/shared.txt"
git -C "$project" add README.md shared.txt
git -C "$project" commit -q -m start
git -C "$project" remote add origin "$public_url"
git -C "$project" push -q origin main
git -C "$project" config core.hooksPath "$hooks_directory"
git -C "$project" switch -q -c feature

failures=0

expect() {
  local label="$1" pattern="$2" output="$3"

  if [[ "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

refute() {
  local label="$1" pattern="$2" output="$3"

  if [[ ! "$output" =~ $pattern ]]; then
    return
  fi

  printf 'FAIL %s: got %s\n' "$label" "$output" >&2
  failures=$((failures + 1))
}

push() {
  if git -C "$project" push "$@" 2>&1; then
    printf 'PUSHED\n'
  else
    printf 'REFUSED\n'
  fi
}

commit_file() {
  local path="$1" content="$2" message="$3"

  mkdir -p "$(dirname "$project/$path")"
  printf '%b' "$content" >"$project/$path"
  git -C "$project" add -- "$path"
  git -C "$project" commit -q -m "$message"
}

fresh_branch() {
  git -C "$project" switch -q -f main
  git -C "$project" branch -q -D "$1" 2>/dev/null || true
  git -C "$project" switch -q -c "$1"
}

remote_has() {
  git -C "$remote" rev-parse --verify --quiet "$1" >/dev/null && printf 'yes\n' || printf 'no\n'
}

commit_file clean.txt 'nothing to see\n' 'Add a clean file'
expect 'a clean push to a public repository goes through' 'PUSHED' "$(push origin feature)"
expect 'the clean branch reached the remote' 'yes' "$(remote_has refs/heads/feature)"

commit_file notes.txt 'first\ncall about ACME-123 today\n' 'Add notes'
output="$(push origin feature)"
expect 'an added line is refused' 'REFUSED' "$output"
expect 'the refusal lists the location and match' 'notes\.txt:2.*ACME-123' "$output"
expect 'the refusal says to remove it and retry' 'Remove.*retry' "$output"
refute 'the refusal never prints other list entries' 'coyote|runner|\[0-9\]|synthetic' "$output"
refute 'a line already on the remote is not flagged' 'README' "$output"
expect 'the refused commit did not reach the remote' "^$(git -C "$project" rev-parse feature~1)$" "$(git -C "$remote" rev-parse feature)"

git -C "$project" config alias.publish push
expect 'a push through a git alias is refused' 'REFUSED' "$(git -C "$project" publish origin feature 2>&1 && printf 'PUSHED\n' || printf 'REFUSED\n')"
expect 'a wrapped push from elsewhere is refused' 'REFUSED' "$(cd "$temporary_root" && env -C "$project" timeout 30 git push origin feature 2>&1 && printf 'PUSHED\n' || printf 'REFUSED\n')"
expect 'a push by URL is refused' 'REFUSED' "$(push "$remote" feature)"

git -C "$project" remote set-url origin "$private_url"
expect 'a private repository is not scanned' 'PUSHED' "$(push origin feature)"
git -C "$project" remote set-url origin "$public_url"
git -C "$project" fetch -q origin

fresh_branch messages
git -C "$project" commit -q --allow-empty -m 'Fix the acme importer'
expect 'a commit message is refused' 'commit [0-9a-f]{7,} message.*acme' "$(push origin messages)"

fresh_branch names
commit_file Acme-plan.txt 'plain\n' 'Add a plan'
expect 'an added file name is refused' 'Acme-plan\.txt.*file name' "$(push origin names)"

fresh_branch renames
commit_file moved.txt 'plain\n' 'Add a file'
push origin renames >/dev/null
git -C "$project" mv moved.txt acme-moved.txt
git -C "$project" commit -q -m 'Rename a file'
expect 'a renamed file name is refused' 'acme-moved\.txt.*file name' "$(push origin renames)"

fresh_branch refnames
commit_file plain.txt 'plain\n' 'Add a plain file'
expect 'a branch name is refused' 'ACME-7-fix \(ref name\)' "$(push origin HEAD:ACME-7-fix)"

fresh_branch tags
commit_file tagged.txt 'plain\n' 'Add a tagged file'
push origin tags >/dev/null
git -C "$project" tag -a v1.0 -m 'Release for acme'
expect 'an annotated tag message is refused' 'tag.*message.*acme' "$(push origin --tags)"
git -C "$project" tag -d v1.0 >/dev/null
git -C "$project" tag acme-v2
expect 'a tag name is refused' 'acme-v2 \(ref name\)' "$(push origin --tags)"
git -C "$project" tag -d acme-v2 >/dev/null

fresh_branch mirrored
git -C "$project" switch -q -c hidden
commit_file hidden.txt 'wile coyote\n' 'Add a hidden line'
git -C "$project" switch -q mirrored
expect 'a mirror push checks every branch' 'hidden\.txt:1' "$(push --mirror origin)"
git -C "$project" branch -q -D hidden

fresh_branch matching
git -C "$project" switch -q -c sibling
push origin sibling >/dev/null
commit_file sibling.txt 'ACME-9\n' 'Add a sibling line'
git -C "$project" switch -q matching
git -C "$project" config push.default matching
expect 'push.default matching checks the matching branches' 'sibling\.txt:1' "$(push origin)"
git -C "$project" config --unset push.default
git -C "$project" switch -q -f main
git -C "$project" branch -q -D sibling

fresh_branch merges
commit_file shared.txt 'ours\n' 'Change the shared line'
git -C "$project" switch -q -c theirs main
commit_file shared.txt 'theirs\n' 'Change the shared line differently'
push origin theirs >/dev/null
git -C "$project" switch -q merges
git -C "$project" merge -q theirs >/dev/null 2>&1 || true
printf 'resolved for acme\n' >"$project/shared.txt"
git -C "$project" add shared.txt
git -C "$project" commit -q --no-edit
expect 'a merge resolution is refused' 'shared\.txt:1.*acme' "$(push origin merges)"
git -C "$project" switch -q -f main
git -C "$project" branch -q -D theirs

fresh_branch binary
printf 'start\0acme\0end\n' >"$project/blob.bin"
git -C "$project" add blob.bin
git -C "$project" commit -q -m 'Add a binary file'
expect 'a binary file is refused' 'blob\.bin.*acme' "$(push origin binary)"

fresh_branch undiffed
printf '*.dat -diff\n' >"$project/.gitattributes"
printf 'secret acme value\n' >"$project/data.dat"
git -C "$project" add .gitattributes data.dat
git -C "$project" commit -q -m 'Add a data file'
expect 'a file marked -diff is refused' 'data\.dat:1.*acme' "$(push origin undiffed)"

fresh_branch split
commit_file split.txt 'the road\nrunner is here\n' 'Add split lines'
expect 'a term split across lines is refused' 'split\.txt:1.*road runner' "$(push origin split)"

fresh_branch bulk
git -C "$project" commit -q --allow-empty -m 'First'
git -C "$project" commit -q --allow-empty -m 'Second'
git -C "$project" config publicRepoGuard.maxCommits 1
expect 'a push past the commit limit is refused' 'REFUSED' "$(push origin bulk)"
expect 'the limit refusal names the limit' 'more than 1' "$(push origin bulk)"
git -C "$project" config --unset publicRepoGuard.maxCommits
expect 'a push under the limit goes through' 'PUSHED' "$(push origin bulk)"

git clone -q "$public_url" "$other"
git -C "$other" switch -q bulk
git -C "$other" commit -q --allow-empty -m 'Someone else'
git -C "$other" push -q origin bulk
git -C "$project" commit -q --allow-empty -m 'Replace their work'
expect 'a force push over commits this clone lacks is checked' 'PUSHED' "$(push --force origin bulk)"

fresh_branch invalid
commit_file invalid.txt 'acme\n' 'Add a line'
printf 'acme\n(unclosed\n' >"$denylist.next"
mv "$denylist" "$denylist.kept"
mv "$denylist.next" "$denylist"
git -C "$project" remote set-url origin "$private_url"
expect 'an invalid pattern never blocks a private repository' 'PUSHED' "$(push origin invalid)"
git -C "$project" remote set-url origin "$public_url"
output="$(push origin HEAD:invalid-public)"
expect 'an invalid pattern refuses a public push with its line number' 'REFUSED' "$output"
expect 'the invalid pattern refusal names the line' 'line 2' "$output"
refute 'the invalid pattern is not printed' 'unclosed' "$output"
rm "$denylist"
expect 'no list lets the push through' 'PUSHED' "$(push origin HEAD:unlisted)"
mv "$denylist.kept" "$denylist"

if ((failures > 0)); then
  exit 1
fi

printf 'public-repo-pre-push tests passed\n'
