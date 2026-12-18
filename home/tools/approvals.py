import itertools
import re

from changes import try_git
from github import action_of, is_bot_request, value_of, writes_through_api
from shell import Command, resolve


def git_parts(command: Command) -> tuple[str, str, list[str]]:
    words, directory = command.words[1:], command.directory

    while words and words[0].startswith("-"):
        if words[0] == "-C" and len(words) > 1:
            directory = resolve(directory, words[1])

        words = words[2:] if words[0] in ("-C", "-c") else words[1:]

    return (directory, words[0], words[1:]) if words else (directory, "", [])


def branch_after(directory: str, arguments: list[str], before: str) -> str:
    if created := value_of(arguments, "-b", "-B", "-c", "-C", "--create", "--orphan"):
        return created

    if "-" in arguments:
        return try_git(directory, "rev-parse", "--abbrev-ref", "@{-1}")

    names = [word for word in arguments if not word.startswith("-")]
    references = [place + names[0] for place in ("refs/heads/", "refs/remotes/origin/") if len(names) == 1]
    exists = any(try_git(directory, "rev-parse", "-q", "--verify", reference) for reference in references)

    return names[0] if exists and "--" not in arguments else before


def push_targets(arguments: list[str]) -> tuple[str, list[str]]:
    takes_value = ("-o", "--push-option", "--receive-pack", "--exec")
    pairs = itertools.pairwise(["", *arguments])
    remote, *names = [word for before, word in pairs if word[:1] != "-" and before not in takes_value] or ["origin"]

    return remote, names


def posts_through_api(words: list[str]) -> bool:
    posts = re.search(
        r"/(comments|reviews|requested_reviewers|merge|merges|releases|dispatches)\b|/pulls( |$)"
        r"|mutation.*(merge|comment|reply|Review\b|\bbody:)",
        " ".join(words),
        re.DOTALL | re.IGNORECASE,
    )

    return bool(posts) and writes_through_api(words)


def prints_env_file(command: Command) -> bool:
    printers = "awk|base64|bat|cat|cut|diff|grep|head|jq|less|more|nl|od|rg|sed|sort|strings|tac|tail|xxd"
    env_file = r"(.*/)?\.env([.*?{\[].*)?(?<!example)(?<!sample)(?<!template)(?<!dist)(?<!schema)"

    files = [word for word in command.words[1:] if not word.startswith("-")]
    files = files[1:] if command.name in ("awk", "grep", "jq", "rg", "sed") else files

    return bool(re.fullmatch(printers, command.name)) and any(re.fullmatch(env_file, word) for word in files)


def needs_yes(command: Command) -> str:
    words = command.words

    if "publish" in words and command.name in ("npm", "pnpm", "yarn", "cargo", "uv") and "--dry-run" not in words:
        return "This publishes a release."

    if prints_env_file(command):
        return "This prints secrets."

    if command.name != "gh":
        return ""

    action = action_of(command)

    if action in ("pr create", "pr new") and not {"--draft", "-d"} & set(words):
        return "Opening it Ready is the user's call. Open a Draft."

    if re.fullmatch("repo (delete|archive|rename)", action) or value_of(words, "-X", "--method").upper() == "DELETE":
        return "This removes or renames something on GitHub."

    if action in ("repo create", "repo edit") and re.search(r"--public|--visibility.public", " ".join(words)):
        return "This makes a repository public."

    if action in {"release create", "release edit", "release delete", "release upload", "workflow run"}:
        return "This can release."

    closing_note = re.fullmatch("(pr|issue) (close|reopen)", action) and value_of(words, "-c", "--comment")
    is_comment = action in {"pr comment", "issue comment"} and not is_bot_request(value_of(words, "-b", "--body"))
    asks_person = action == "pr review" or any(word.startswith("--add-reviewer") for word in words)
    is_post = closing_note or is_comment or asks_person or posts_through_api(words)

    return "This posts as the user, who approves the exact text first." if is_post else ""
