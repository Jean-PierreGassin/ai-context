import re
import shlex

PUNCTUATION = ";&|()<>\n"


def hide_literals(text: str) -> str:
    heredoc = r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n.*?^[ \t]*\2[ \t]*$"
    quoted_or_comment = r"\\.|\"(?:\\.|[^\"\\])*\"|'[^']*'|(?<![^\s;&|(])#[^\n]*"
    hidden = str.maketrans("$`<>", "\ue000\ue001\ue002\ue003")

    def hide(match: re.Match[str]) -> str:
        if match[0].startswith('"'):
            return re.sub(r"\\.", lambda escape: escape[0].translate(hidden), match[0])

        return "" if match[0].startswith("#") else match[0].translate(hidden)

    commands_only = re.sub(heredoc, r"\3", text.replace("\\\n", " "), flags=re.DOTALL | re.MULTILINE)
    without_comments = re.sub(quoted_or_comment, hide, commands_only, flags=re.DOTALL)

    return re.sub(r"(?<![^\s;&|(])\d+(?=[<>])", "", without_comments)


def show_literals(text: str) -> str:
    return text.translate(str.maketrans("\ue000\ue001\ue002\ue003", "$`<>"))


def tokens(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""

    try:
        return list(lexer)
    except ValueError:
        return text.split()
