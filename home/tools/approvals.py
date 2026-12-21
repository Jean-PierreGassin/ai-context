import itertools
import pathlib
import re

from changes import STATE, try_git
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


def unassigned_pr(command: Command) -> str:
    words = command.words
    is_create = command.name == "gh" and action_of(command) in ("pr create", "pr new") and "--help" not in words
    is_assigned = any(re.match(r"-[b-zA-Z]*a|--assignee(=|$)", word) for word in words)

    return "Assign it to the user: add --assignee @me." if is_create and not is_assigned else ""


def unread_write_pr(command: Command, session: str) -> str:
    rules, given = pathlib.Path(__file__).parents[1] / "skills" / "write-pr" / "SKILL.md", STATE / "write-pr-given"
    action = action_of(command) if command.name == "gh" else ""
    texts = any(re.match(r"(-b|-t|-F|--body|--body-file|--title)(=|$)", word) for word in command.words)
    writes = action in ("pr create", "pr new") or (action == "pr edit" and texts)
    is_given = given.is_file() and session in given.read_text().split()

    if not (session and writes and rules.is_file()) or is_given:
        return ""

    return f"Write the title and body by write-pr, which follows, then run the command again.\n\n{rules.read_text()}"


def remember_write_pr(session: str) -> None:
    given = STATE / "write-pr-given"
    given.parent.mkdir(parents=True, exist_ok=True)

    with given.open("a") as file:
        file.write(f"{session}\n")


def needs_yes(command: Command) -> str:
    words = command.words

    if "publish" in words and command.name in ("npm", "pnpm", "yarn", "cargo", "uv") and "--dry-run" not in words:
        return "This publishes a release."

    return github_question(words, action_of(command)) if command.name == "gh" else ""


def github_question(words: list[str], action: str) -> str:
    if action in ("pr create", "pr new") and not {"--draft", "-d"} & set(words):
        return "Opening it Ready is the user's call. Open a Draft."

    if re.fullmatch("repo (delete|archive|rename)", action) or value_of(words, "-X", "--method").upper() == "DELETE":
        return "This removes or renames something on GitHub."

    return release_question(words, action)


def release_question(words: list[str], action: str) -> str:
    if action in ("repo create", "repo edit") and re.search(r"--public|--visibility.public", " ".join(words)):
        return "This makes a repository public."

    if action in {"release create", "release edit", "release delete", "release upload", "workflow run"}:
        return "This can release."

    return post_question(words, action)


def post_question(words: list[str], action: str) -> str:
    closing_note = re.fullmatch("(pr|issue) (close|reopen)", action) and value_of(words, "-c", "--comment")
    is_comment = action in {"pr comment", "issue comment"} and not is_bot_request(value_of(words, "-b", "--body"))
    asks_person = action == "pr review" or any(word.startswith("--add-reviewer") for word in words)
    is_post = closing_note or is_comment or asks_person or posts_through_api(words)

    return "This posts as the user, who approves the exact text first." if is_post else ""
