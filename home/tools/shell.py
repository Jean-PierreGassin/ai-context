import os
import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass, field

from changes import root_of

UNKNOWN = "\0"
PUNCTUATION = ";&|()<>\n"
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n.*?^[ \t]*\2[ \t]*$", re.DOTALL | re.MULTILINE)
SUBSTITUTION = re.compile(r"[$<>]\(([^()]*)\)|`([^`]*)`")
ASSIGNMENT = re.compile(r"([A-Za-z_]\w*)=(.*)", re.DOTALL)
VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)(?::?[-?+=]([^}]*))?\})")
KEYWORDS = {"{", "}", "!", "if", "then", "else", "elif", "fi", "do", "done", "while", "until"}
WRAPPERS = {"sudo", "env", "command", "nohup", "time", "exec", "xargs"}
SHELLS = {"sh", "bash", "zsh"}


@dataclass
class Command:
    words: list[str]
    directory: str
    environment: dict[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return os.path.basename(self.words[0]) if self.words else ""


def tokens(text: str) -> list[str]:
    for source in (text, re.sub(r"(^|\s)#[^\n]*", r"\1", text)):
        lexer = shlex.shlex(source, posix=True, punctuation_chars=PUNCTUATION)
        lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""

        try:
            return list(lexer)
        except ValueError:
            continue

    return text.split()


def expand(word: str, variables: dict[str, str]) -> str:
    def value(match: re.Match[str]) -> str:
        plain, braced, default = match.groups()
        name = plain or braced

        return variables.get(name, os.environ.get(name, "")) or default or ""

    return VARIABLE.sub(value, word)


def resolve(directory: str, path: str) -> str:
    return os.path.normpath(os.path.join(directory, os.path.expanduser(path)))


def split_words(text: str) -> Iterator[tuple[str, list[str]]]:
    words: list[str] = []
    skips_next = False

    for token in [*tokens(text), "\n"]:
        is_operator = bool(token) and set(token) <= set(PUNCTUATION)

        if is_operator and set(token) & set("<>"):
            words = words[:-1] if words and words[-1].isdigit() else words
            skips_next = True
        elif is_operator:
            yield token, words
            words, skips_next = [], False
        elif skips_next:
            skips_next = False
        else:
            words.append(token)


def unwrap(words: list[str], variables: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    environment: dict[str, str] = {}
    is_wrapped = False

    while words:
        assignment = ASSIGNMENT.fullmatch(words[0])

        if assignment:
            environment[assignment[1]] = expand(assignment[2], variables)
        elif words[0] in WRAPPERS:
            is_wrapped = True
        elif words[0] not in KEYWORDS and not (is_wrapped and words[0].startswith("-")):
            break

        words = words[1:]

    return words, environment


def commands(text: str, directory: str, variables: dict[str, str] | None = None) -> Iterator[Command]:
    variables = {} if variables is None else variables
    text = HEREDOC.sub(r"\3", text.replace("\\\n", " "))

    while found := SUBSTITUTION.search(text):
        inner = (found[1] or found[2] or "").strip()
        yield from commands(inner, directory, dict(variables))
        result = root_of(directory) if inner == "git rev-parse --show-toplevel" else UNKNOWN
        text = text[: found.start()] + result + text[found.end() :]

    outer, exported = [], {}

    for operator, raw_words in split_words(text):
        words, environment = unwrap(raw_words, variables)
        words = [expand(word, variables) for word in words]
        command = Command(words, directory, exported | environment)

        if not words:
            variables.update(environment)
        elif command.name in ("export", "local", "readonly", "declare"):
            assigned = dict(match.groups() for match in map(ASSIGNMENT.fullmatch, words[1:]) if match)
            variables.update(assigned)
            exported |= assigned if command.name == "export" else {}
        elif command.name in ("for", "read"):
            variables.update({name: UNKNOWN for name in words[1:] if name.isidentifier()})
        elif command.name == "cd" and UNKNOWN not in words[-1]:
            directory = resolve(directory, words[-1] if len(words) > 1 else "~")
        elif command.name in SHELLS | {"eval"} and (script := script_of(words)):
            yield from commands(script, directory, variables)
        else:
            yield command

        outer += [directory] * operator.count("(")

        for _ in range(min(operator.count(")"), len(outer))):
            directory = outer.pop()


def script_of(words: list[str]) -> str:
    if words[0] == "eval":
        return " ".join(words[1:])

    flag = next((index for index, word in enumerate(words) if re.fullmatch(r"-[a-z]*c", word)), len(words))

    return words[flag + 1] if flag + 1 < len(words) else ""
