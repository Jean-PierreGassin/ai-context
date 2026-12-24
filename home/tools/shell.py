import os
import pathlib
import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass

from changes import root_of
from quoting import PUNCTUATION, hide_literals, show_literals, tokens

UNKNOWN = "\0"
CHECKED_OUT = "\0branch"
ASSIGNMENT = re.compile(r"([A-Za-z_]\w*)=(.*)", re.DOTALL)


@dataclass
class Command:
    words: list[str]
    directory: str
    environment: dict[str, str]

    @property
    def name(self) -> str:
        return self.words[0].rpartition("/")[2] if self.words else ""

    @property
    def hands_over(self) -> bool:
        is_runner = self.name in ("op", "rex") or any(word.endswith(("pane.py", "record.py")) for word in self.words)

        return "--" in self.words and is_runner


def expand(word: str, variables: dict[str, str]) -> str:
    def value(match: re.Match[str]) -> str:
        plain, braced, default = match.groups()
        name = plain or braced

        return variables.get(name, os.environ.get(name, "")) or default or ""

    return re.sub(r"\$(?:(\w+)|\{(\w+)(?::?[-?+=]([^}]*))?\})", value, word)


def resolve(directory: str, path: str) -> str:
    return os.path.normpath(pathlib.Path(directory, os.path.expanduser(path)))  # noqa: PTH111, RUF100


def split_words(text: str) -> Iterator[tuple[str, list[str]]]:
    words: list[str] = []
    skips_next = False

    for token in [*tokens(text), "\n"]:
        is_operator = bool(token) and set(token) <= set(PUNCTUATION)

        if is_operator and set(token) & set("<>"):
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
    takes_value = ("-u", "-g", "-I", "-C")
    keywords = {"{", "}", "!", "if", "then", "else", "elif", "fi", "do", "done", "while", "until"}

    while words:
        assignment = ASSIGNMENT.fullmatch(words[0])

        if assignment:
            environment[assignment[1]] = expand(assignment[2], variables)
        elif words[0] in {"sudo", "env", "command", "nohup", "time", "exec", "xargs", "nice", "timeout"}:
            is_wrapped = True
        elif words[0] not in keywords and not (is_wrapped and re.match(r"-|[\d.]+[smhd]?$", words[0])):
            break
        elif is_wrapped and words[0] in takes_value:
            words = words[1:]

        words = words[1:]

    return words, environment


def commands(
    text: str, directory: str, variables: dict[str, str] | None = None, inherited: dict[str, str] | None = None
) -> Iterator[Command]:
    variables = {} if variables is None else variables
    text = hide_literals(text)

    while found := re.search(r"[$<>]\(([^()]*)\)|`([^`]*)`", text):
        inner = (found[1] or found[2] or "").strip()
        yield from commands(inner, directory, dict(variables))
        replacement = root_of(directory) if inner == "git rev-parse --show-toplevel" else UNKNOWN

        if re.match(
            r"git (-C \S+ )?(branch --show-current|(rev-parse --abbrev-ref|symbolic-ref .*--short) HEAD)", inner
        ):
            replacement = CHECKED_OUT

        text = text[: found.start()] + replacement + text[found.end() :]

    outer, exported = [], dict(inherited or {})

    for operator, raw_words in split_words(text):
        words, environment = unwrap(raw_words, variables)
        words = [show_literals(expand(word, variables)) for word in words]
        command = Command(words, directory, exported | environment)

        if not words:
            variables.update(environment)
        elif command.name in ("export", "local", "readonly", "declare"):
            variables.update(match.groups() for match in map(ASSIGNMENT.fullmatch, words[1:]) if match)
            named = [word.partition("=")[0] for word in words[1:]] if command.name == "export" else []
            exported |= {name: variables.get(name, "") for name in named}
        elif command.name in ("for", "read"):
            variables.update({name: UNKNOWN for name in words[1:] if name.isidentifier()})
        elif command.name == "cd" and UNKNOWN not in words[-1] and words[-1] != "-":
            directory = resolve(directory, words[-1] if len(words) > 1 else "~")
        elif command.name in {"sh", "bash", "zsh", "eval"} and (script := script_of(words)):
            yield from commands(script, directory, variables, command.environment)
        else:
            yield command

            if command.hands_over:
                split = words.index("--")
                given = [ASSIGNMENT.fullmatch(word.removeprefix("--env=")) for word in words[:split]]
                passed = command.environment | dict(match.groups() for match in given if match)
                yield from commands(shlex.join(words[split + 1 :]), directory, variables, passed)

        outer += [directory] * operator.count("(")

        for _ in range(min(operator.count(")"), len(outer))):
            directory = outer.pop()


def script_of(words: list[str]) -> str:
    if words[0] == "eval":
        return " ".join(words[1:])

    flag = next((index for index, word in enumerate(words) if re.fullmatch(r"-[a-z]*c", word)), len(words))

    return words[flag + 1] if flag + 1 < len(words) else ""
