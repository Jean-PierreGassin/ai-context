import re
from typing import NamedTuple

SLASH_COMMENT = r"(?<!:)//[^\n]*"
BLOCK_COMMENT = r"/\*.*?(?:\*/|\Z)"
MARKUP_COMMENT = r"<!--.*?-->"
HASH_COMMENT = r"(?<!\S)#(?![!{])[^\n]*"
PHP_HASH_COMMENT = r"(?<!\S)#(?!\[)[^\n]*"
DASH_COMMENT = r"--[^\n]*"

STRING = r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'"
HCL_STRING = r"\"(?:\\.|\$\{[^}\n]*\}|[^\"\\\n])*\""
MULTILINE_STRING = r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"
TRIPLE_QUOTED = r"\"\"\"(?:\\.|.)*?\"\"\"|'''(?:\\.|.)*?'''"
TEMPLATE_LITERAL = r"`(?:\\.|[^`\\])*`"
REGEX_LITERAL = r"(?<=[(,=:\[!&|?{;])\s*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n])+/[a-z]*"
HEREDOC = r"<<[<-]?[ \t]*(?P<quote>['\"]?)(?P<tag>\w+)(?P=quote)[^\n]*\n.*?^[ \t]*(?P=tag)\b"
RUST_RAW_STRING = r"r(?P<hashes>#+)\".*?\"(?P=hashes)"
RUST_LIFETIME = r"'[A-Za-z_]\w*(?!['\w])"

SLASH_COMMENTS = (SLASH_COMMENT, BLOCK_COMMENT, MARKUP_COMMENT)
CODE_STRINGS = (TRIPLE_QUOTED, TEMPLATE_LITERAL, STRING)
SCRIPTS = "ts tsx js jsx mjs cjs vue"
BRACED = "go swift kt kts java cs c h cc cpp cxx hpp hh m mm scala dart groovy zig"
SYNTAXES = (
    (SCRIPTS, SLASH_COMMENTS, (REGEX_LITERAL, *CODE_STRINGS)),
    (f"{BRACED} scss less", SLASH_COMMENTS, CODE_STRINGS),
    ("rs", SLASH_COMMENTS, (RUST_RAW_STRING, RUST_LIFETIME, *CODE_STRINGS)),
    ("php", (SLASH_COMMENT, BLOCK_COMMENT, PHP_HASH_COMMENT), (HEREDOC, MULTILINE_STRING)),
    ("blade.php json jsonc json5", (SLASH_COMMENT, BLOCK_COMMENT), (STRING,)),
    ("css", (BLOCK_COMMENT,), (STRING,)),
    ("sh bash zsh", (HASH_COMMENT,), (HEREDOC, STRING)),
    ("py yml yaml toml rb rake pl pm r ex exs jl ps1", (HASH_COMMENT,), (TRIPLE_QUOTED, STRING)),
    ("lua hs", (DASH_COMMENT,), (STRING,)),
    ("tf tfvars hcl", (HASH_COMMENT, SLASH_COMMENT, BLOCK_COMMENT), (HEREDOC, HCL_STRING)),
)
ACROSS_LINES = re.DOTALL | re.MULTILINE
TOKENS = {
    f".{extension}": re.compile(f"(?P<comment>{'|'.join(comments)})|(?P<string>{'|'.join(strings)})", ACROSS_LINES)
    for extensions, comments, strings in SYNTAXES
    for extension in extensions.split()
}


class Lexed(NamedTuple):
    code: str
    text: str
    comments: list[tuple[int, str]]


def blanked(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def blanked_string(text: str) -> str:
    if text[0] in "'\"`" and text[0] == text[-1] and "\n" not in text:
        return text[0] + blanked(text[1:-1]) + text[-1]

    return blanked(text)


def collapsed(text: str) -> str:
    while (shorter := re.sub(r"\([^()\[\]{}]*\)|\[[^()\[\]{}]*\]|\{[^()\[\]{}]*\}", "_", text)) != text:
        text = shorter

    return text


def lex(extension: str, source: str) -> Lexed:
    if extension not in TOKENS:
        return Lexed(source, source, [])

    code, text, comments, position = "", "", [], 0

    for token in TOKENS[extension].finditer(source):
        is_comment = token.lastgroup == "comment"
        between = source[position : token.start()]
        code += between + (blanked(token[0]) if is_comment else blanked_string(token[0]))
        text += between + (blanked(token[0]) if is_comment else token[0])
        position = token.end()

        if is_comment:
            comments.append((source.count("\n", 0, token.start()) + 1, token[0]))

    return Lexed(code + source[position:], text + source[position:], comments)
