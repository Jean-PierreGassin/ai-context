from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

HEREDOC = re.compile(
    r"<<(?P<dash>-)?[ \t]*(?P<escape>\\?)(?P<quote>['\"]?)(?P<delimiter>[^\s'\"<>|&;()]+)(?P=quote)(?P<rest>[^\n]*)\n"
    r"(?P<body>.*?)\n(?(dash)\t*)(?P=delimiter)[ \t]*(?=\n|$)",
    re.DOTALL,
)
HEREDOC_PLACEHOLDER = re.compile(r"__heredoc_(\d+)__")
VARIABLE = re.compile(r"\$\{?(\w+)\}?")
ASSIGNMENT = re.compile(r"\w+=")
COMMAND_SEPARATORS = {";", "&", "&&", "||", "|", "\n"}
SUBSHELL_OPENERS = {"(", "$("}
REDIRECTS = {"<", ">", ">>", "<<<", ">&", "<&", ">|"}
WRAPPER_OPTIONS_WITH_VALUES = {
    "command": set(),
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "nohup": set(),
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "sudo": {"-u", "--user", "-g", "--group", "-D", "--chdir", "-h", "--host", "-p", "--prompt", "-r", "--role", "-t", "--type", "-U", "--other-user", "-C", "--close-from", "-T", "--command-timeout"},
    "time": set(),
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "xargs": {"-I", "-L", "-n", "-P", "-d", "-E", "-s", "-a"},
}
WRAPPER_OPERAND_COUNTS = {"timeout": 1}
DIRECTORY_OPTIONS = {"env": {"-C", "--chdir"}, "sudo": {"-D", "--chdir"}}
COMMAND_PREFIXES = {"then", "do", "else", "elif", "if", "while", "until", "{", "!", *WRAPPER_OPTIONS_WITH_VALUES}
DECLARATIONS = {"export", "local", "declare"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
SHELL_OPTIONS_WITH_VALUES = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
GIT_OPTIONS_WITH_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
PUSH_OPTIONS_WITH_VALUES = frozenset({"--repo", "--receive-pack", "--exec", "-o", "--push-option"})


@dataclass(frozen=True)
class Word:
    text: str
    quoted: bool
    expands: bool = False


@dataclass(frozen=True)
class Heredoc:
    body: str
    expands: bool


@dataclass(frozen=True)
class SimpleCommand:
    directory: str | None
    program: str
    words: list[str]
    quoted: list[bool]
    assignments: list[str]
    variables: dict[str, str]
    follows_pipe: bool
    expanding: list[bool] = field(default_factory=list)
    wrappers: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.words[0].lower()

    def line(self) -> str:
        program = expand(self.program, self.variables) or self.program
        arguments = ['""' if is_quoted else word for word, is_quoted in zip(self.words[1:], self.quoted[1:])]

        return " ".join([*self.assignments, program, *arguments])


@dataclass(frozen=True)
class Arguments:
    flags: set[str]
    values: dict[str, list[str]]
    operands: list[str]

    def value(self, *options: str) -> str:
        found = [value for option in options for value in self.values.get(option, [])]

        return found[-1] if found else ""


@dataclass(frozen=True)
class Prefixes:
    assignments: list[str]
    directory: str | None
    wrappers: list[str]


def split_heredocs(command: str) -> tuple[str, list[Heredoc]]:
    heredocs: list[Heredoc] = []

    def placeholder(heredoc: re.Match[str]) -> str:
        body = heredoc.group("body")
        is_literal = bool(heredoc.group("escape") or heredoc.group("quote"))
        heredocs.append(Heredoc(body, not is_literal and any(character in body for character in "$`")))

        return " __heredoc_" + str(len(heredocs) - 1) + "__ " + heredoc.group("rest")

    previous = None

    while previous != command:
        previous = command
        command = HEREDOC.sub(placeholder, command)

    return command, heredocs


def quoted_text(command: str, start: int, has_escapes: bool) -> tuple[str, int, bool]:
    quote = command[start]
    text = []
    index = start + 1
    expands = False

    while index < len(command) and command[index] != quote:
        if command[index] == "\\" and has_escapes and index + 1 < len(command):
            index += 1
        elif quote == '"' and command[index] in "$`":
            expands = True

        text.append(command[index])
        index += 1

    return "".join(text), index + 1, expands


def operator_at(command: str, index: int) -> str:
    for operator in ("&&", "||", "$(", ">>", "<<<", ">&", "<&", ">|", ";", "&", "|", "(", ")", "\n", "<", ">"):
        if command.startswith(operator, index):
            return operator

    return ""


def tokens(command: str) -> Iterator[Word | str]:
    characters: list[str] = []
    is_quoted = False
    expands = False
    index = 0

    def word() -> Iterator[Word]:
        nonlocal characters, is_quoted, expands

        if characters or is_quoted:
            yield Word("".join(characters), is_quoted, expands)

        characters, is_quoted, expands = [], False, False

    while index < len(command):
        character = command[index]
        operator = operator_at(command, index)

        if command.startswith("\\\n", index):
            index += 2
        elif character == "\\":
            characters.append(command[index + 1 : index + 2])
            index += 2
        elif character in "'\"" or command.startswith("$'", index):
            is_ansi_c = character == "$"
            text, index, quoted_expands = quoted_text(command, index + is_ansi_c, character == '"' or is_ansi_c)
            characters.append(text)
            is_quoted = True
            expands = expands or quoted_expands
        elif character == "#" and not characters and not is_quoted:
            index = command.find("\n", index) if "\n" in command[index:] else len(command)
        elif character in " \t\r":
            yield from word()
            index += 1
        elif operator in REDIRECTS and "".join(characters).isdigit():
            characters = []
            yield operator
            index += len(operator)
        elif operator:
            expands = expands or operator == "$("
            yield from word()
            yield operator
            index += len(operator)
        else:
            characters.append(character)
            expands = expands or character in "$`"
            index += 1

    yield from word()


def expand(text: str, variables: dict[str, str]) -> str | None:
    expanded = VARIABLE.sub(lambda match: variables.get(match.group(1), "$"), text)

    if "$" in expanded or "`" in expanded:
        return None

    return os.path.expanduser(expanded)


def resolve(directory: str | None, path: str, variables: dict[str, str]) -> str | None:
    expanded = expand(path, variables)

    if directory is None or expanded is None:
        return None

    return os.path.join(directory, expanded)


@dataclass
class Location:
    directory: str | None
    previous: str | None
    pushed: list[str | None] = field(default_factory=list)

    def change(self, words: list[str], variables: dict[str, str]) -> None:
        target = words[1] if len(words) > 1 else "~"

        if words[0] == "popd":
            self.directory = self.pushed.pop() if self.pushed else None
            return

        if words[0] == "pushd":
            self.pushed.append(self.directory)

        new_directory = self.previous if target == "-" else resolve(self.directory, target, variables)
        self.previous, self.directory = self.directory, new_directory


def remember_assignment(word: str, following_word: str, variables: dict[str, str]) -> None:
    name, _, value = word.partition("=")

    if following_word and following_word not in DECLARATIONS:
        return

    expanded = expand(value, variables)

    if expanded is None:
        variables.pop(name, None)
        return

    variables[name] = expanded


def without_wrapper_options(wrapper: str, words: list[Word], variables: dict[str, str], directory: str | None) -> str | None:
    options_with_values = WRAPPER_OPTIONS_WITH_VALUES[wrapper]

    while words and words[0].text.startswith("-") and words[0].text != "-":
        option = words.pop(0).text

        if option == "--":
            break

        name, separator, value = option.partition("=")

        if name in options_with_values and not separator and words:
            value = words.pop(0).text

        if name in DIRECTORY_OPTIONS.get(wrapper, set()):
            directory = resolve(directory, value, variables)

    del words[: WRAPPER_OPERAND_COUNTS.get(wrapper, 0)]

    return directory


def without_prefixes(words: list[Word], variables: dict[str, str], directory: str | None) -> Prefixes:
    assignments = []
    wrappers = []

    while words and (words[0].text in COMMAND_PREFIXES or words[0].text in DECLARATIONS or ASSIGNMENT.match(words[0].text)):
        prefix = words.pop(0)

        if ASSIGNMENT.match(prefix.text):
            assignments.append(prefix.text)
            remember_assignment(prefix.text, words[0].text if words else "", variables)

        if prefix.text in WRAPPER_OPTIONS_WITH_VALUES:
            wrappers.append(prefix.text)
            directory = without_wrapper_options(prefix.text, words, variables, directory)

    return Prefixes(assignments, directory, wrappers)


def shell_string(words: list[str]) -> str | None:
    if os.path.basename(words[0]).lower() == "eval":
        return " ".join(words[1:])

    if os.path.basename(words[0]).lower() not in SHELLS:
        return None

    remaining = words[1:]
    runs_string = False

    while remaining and remaining[0][:1] in "-+" and remaining[0] not in ("-", "--"):
        option = remaining.pop(0)

        if option in SHELL_OPTIONS_WITH_VALUES and remaining:
            remaining.pop(0)
        elif not option.startswith("--") and "c" in option[1:]:
            runs_string = True

    return remaining[0] if runs_string and remaining else None


def commands(command: str, directory: str | None = None, inherited: dict[str, str] | None = None) -> Iterator[SimpleCommand]:
    variables = dict(os.environ if inherited is None else inherited)
    location = Location(directory, None)
    saved_locations: list[tuple[str | None, str | None]] = []
    words: list[Word] = []
    follows_pipe = False

    def finish() -> Iterator[SimpleCommand]:
        prefixes = without_prefixes(words, variables, location.directory)
        texts = [word.text for word in words]
        inner = shell_string(texts) if texts else None

        if texts and texts[0] in ("cd", "pushd", "popd"):
            location.change(texts, variables)
        elif inner is not None:
            yield from commands(inner, prefixes.directory, variables)
        elif texts:
            yield SimpleCommand(
                prefixes.directory,
                texts[0],
                [os.path.basename(texts[0]), *texts[1:]],
                [word.quoted for word in words],
                prefixes.assignments,
                dict(variables),
                follows_pipe,
                [word.expands for word in words],
                prefixes.wrappers,
            )

        words.clear()

    for token in tokens(split_heredocs(command)[0]):
        if isinstance(token, Word) or token in REDIRECTS:
            words.append(token if isinstance(token, Word) else Word(token, False))
            continue

        yield from finish()
        follows_pipe = token == "|"

        if token in SUBSHELL_OPENERS:
            saved_locations.append((location.directory, location.previous))
        elif token == ")" and saved_locations:
            location.directory, location.previous = saved_locations.pop()

    yield from finish()


def parse_arguments(
    arguments: list[str],
    options_with_values: frozenset[str] = frozenset(),
    attached_options: frozenset[str] = frozenset(),
    digit_options: frozenset[str] = frozenset(),
    first_operand_ends_options: bool = False,
) -> Arguments:
    flags: set[str] = set()
    values: dict[str, list[str]] = {}
    operands: list[str] = []
    remaining = list(arguments)
    options_ended = False

    while remaining:
        argument = remaining.pop(0)

        if options_ended or argument == "-" or not argument.startswith("-"):
            operands.append(argument)
            options_ended = options_ended or first_operand_ends_options
        elif argument == "--":
            options_ended = True
        elif argument.startswith("--"):
            name, separator, value = argument.partition("=")
            flags.add(name)

            if separator or (name in options_with_values and remaining):
                values.setdefault(name, []).append(value if separator else remaining.pop(0))
        else:
            short_options(argument[1:], remaining, flags, values, options_with_values, attached_options, digit_options)

    return Arguments(flags, values, operands)


def short_options(
    letters: str,
    remaining: list[str],
    flags: set[str],
    values: dict[str, list[str]],
    options_with_values: frozenset[str],
    attached_options: frozenset[str],
    digit_options: frozenset[str],
) -> None:
    position = 0

    while position < len(letters):
        option = "-" + letters[position]
        rest = letters[position + 1 :]
        flags.add(option)

        if option in digit_options:
            digits = len(rest) - len(rest.lstrip("0123456789"))
            position += 1 + digits
            continue

        if option in attached_options or (option in options_with_values and rest):
            values.setdefault(option, []).append(rest)
            return

        if option in options_with_values and remaining:
            values.setdefault(option, []).append(remaining.pop(0))
            return

        position += 1


def git_invocation(words: list[str]) -> tuple[Arguments, str, list[str]]:
    global_options = parse_arguments(words[1:], frozenset(GIT_OPTIONS_WITH_VALUES), first_operand_ends_options=True)
    subcommand = global_options.operands[0] if global_options.operands else ""

    return global_options, subcommand, global_options.operands[1:]


def without_redirects(words: list[str]) -> list[str]:
    kept: list[str] = []
    skips_next = False

    for word in words:
        if not skips_next and word not in REDIRECTS:
            kept.append(word)

        skips_next = word in REDIRECTS and not skips_next

    return kept


def split_refspec(refspec: str) -> tuple[str, str]:
    source, _, destination = refspec.removeprefix("+").partition(":")

    return source, destination
