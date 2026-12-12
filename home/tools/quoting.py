import re
import shlex

PUNCTUATION = ";&|()<>\n"


def hide_literals(text: str) -> str:
    heredoc = r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n.*?^[ \t]*\2[ \t]*$"
    quoted = r"\\.|\"(?:\\.|[^\"\\])*\"|'[^']*'"
    hidden = str.maketrans("$`<>", "\ue000\ue001\ue002\ue003")

    def hide(match: re.Match[str]) -> str:
        if match[0].startswith('"'):
            return re.sub(r"\\.", lambda escape: escape[0].translate(hidden), match[0])

        return match[0].translate(hidden)

    commands_only = re.sub(heredoc, r"\3", text.replace("\\\n", " "), flags=re.DOTALL | re.MULTILINE)

    return re.sub(quoted, hide, commands_only, flags=re.DOTALL)


def show_literals(text: str) -> str:
    return text.translate(str.maketrans("\ue000\ue001\ue002\ue003", "$`<>"))


def tokens(text: str) -> list[str]:
    for source in (text, re.sub(r"(^|\s)#[^\n]*", r"\1", text)):
        lexer = shlex.shlex(source, posix=True, punctuation_chars=PUNCTUATION)
        lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""

        try:
            return list(lexer)
        except ValueError:
            continue

    return text.split()
