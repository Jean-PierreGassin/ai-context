import itertools
import pathlib
import re

from changes import try_git
from github import action_of, is_bot_request, value_of, writes_through_api
from shell import UNKNOWN, Command, resolve


def git_parts(command: Command) -> tuple[str, str, list[str]]:
    words, directory = command.words[1:], command.directory

    while words and words[0].startswith("-"):
        if words[0] == "-C" and len(words) > 1:
            directory = resolve(directory, words[1])

        words = words[2:] if words[0] in ("-C", "-c") else words[1:]

    return (directory, words[0], words[1:]) if words else (directory, "", [])


def turns_hooks_off_for_good(directory: str, arguments: list[str]) -> bool:
    change = re.search(r"(--unset\S* |unset )?core\.hooksPath ?(\S*)", " ".join(arguments), re.IGNORECASE)

    if not change or not (change[1] or change[2]):
        return False

    hooks = pathlib.Path(resolve(directory, change[2]))

    return bool(change[1]) or not hooks.is_dir() or not any(hooks.iterdir())


def skips_hooks(command: Command) -> bool:
    if command.name != "git":
        return False

    directory, subcommand, arguments = git_parts(command)
    hooked = {"commit", "push", "pull", "merge", "am", "rebase", "cherry-pick", "revert"}
    takes_value = {"-m", "--message", "-F", "--file", "-C", "-c", "--author", "--date", "--trailer", "-t", "--template"}
    flags = [word for before, word in itertools.pairwise(["", *arguments]) if before not in takes_value]
    has_short_flag = subcommand == "commit" and any(re.match(r"-[aeqsvzp]*n", flag) for flag in flags)
    turns_hooks_off = re.search(r"core\.hooksPath=(/dev/null)?(\s|$)", " ".join(command.words), re.IGNORECASE)
    skips_manager = any(name in command.environment for name in ("HUSKY", "LEFTHOOK", "SKIP"))

    if subcommand == "config":
        return turns_hooks_off_for_good(directory, arguments)

    return subcommand in hooked and bool("--no-verify" in flags or has_short_flag or turns_hooks_off or skips_manager)


def branch_after(directory: str, arguments: list[str], before: str) -> str:
    if created := value_of(arguments, "-b", "-B", "-c", "-C", "--create", "--orphan"):
        return created

    if "-" in arguments:
        return try_git(directory, "rev-parse", "--abbrev-ref", "@{-1}")

    names = [word for word in arguments if not word.startswith("-")]
    references = [place + names[0] for place in ("refs/heads/", "refs/remotes/origin/") if len(names) == 1]
    exists = any(try_git(directory, "rev-parse", "-q", "--verify", reference) for reference in references)

    return names[0] if exists and "--" not in arguments else before


def pushed_to_shared_branch(command: Command, switched_to: str, new_tags: list[str]) -> str:
    directory, _, arguments = git_parts(command)
    names = [word for word in arguments if not word.startswith("-")][1:]
    branch = switched_to or try_git(directory, "branch", "--show-current")
    destinations = {name.lstrip("+").rpartition(":")[2].removeprefix("refs/heads/") for name in names}
    destinations = {name for name in destinations if UNKNOWN not in name}
    tags = [*try_git(directory, "tag", "--list").split(), *new_tags]
    trunk = try_git(directory, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")

    if any(re.match(r"--force|-[a-z]*f|--mirror|--all|--branches", word) or word.startswith("+") for word in arguments):
        return "This can rewrite published history or push the main branch."

    if any(
        word in ("--tags", "--follow-tags", "tag") or word in tags or re.match(r"(refs/tags/|v?\d+\.\d+)", word)
        for word in arguments
    ):
        return "Pushing a tag can release."

    is_trunk = {branch if name == "HEAD" else name for name in destinations or {branch}} & {
        "main",
        "master",
        trunk or "main",
    }

    return "This pushes straight to the main branch." if is_trunk else ""


def posts_through_api(words: list[str]) -> bool:
    shared = r"/(comments|reviews|requested_reviewers|merge|merges|releases|dispatches)\b|/pulls( |$)|mutation.*(merge|comment|reply|Review\b|\bbody:)"

    return writes_through_api(words) and bool(re.search(shared, " ".join(words), re.DOTALL | re.IGNORECASE))


def needs_yes(command: Command, switched_to: str, new_tags: list[str]) -> str:
    words = command.words

    if command.name == "git" and git_parts(command)[1] == "push" and "--dry-run" not in words:
        return pushed_to_shared_branch(command, switched_to, new_tags)

    if "publish" in words and command.name in ("npm", "pnpm", "yarn", "cargo", "uv") and "--dry-run" not in words:
        return "This publishes a release."

    if command.name.startswith("python") and "--after-person" in words:
        return "Only the user can reopen the final check after three failed rounds."

    if command.name != "gh":
        return ""

    action = action_of(command)

    if action in ("pr create", "pr new") and not {"--draft", "-d"} & set(words):
        return "This opens a Ready pull request, which is the user's call. Open it as a Draft."

    if action in {"release create", "release edit", "release delete", "release upload", "workflow run"}:
        return "This can release."

    closing_note = action in {"pr close", "pr reopen", "issue close", "issue reopen"} and value_of(
        words, "-c", "--comment"
    )
    is_comment = closing_note or (
        action in {"pr comment", "issue comment"} and not is_bot_request(value_of(words, "-b", "--body"))
    )

    if is_comment or action == "pr review" or "--add-reviewer" in words or posts_through_api(words):
        return "This posts as the user, who approves the exact text first."

    return ""
