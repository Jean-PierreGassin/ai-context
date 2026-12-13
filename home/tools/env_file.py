import os
import pathlib
import re


def read(path: str) -> dict[str, str]:
    start = r"^[ \t]*(?:export[ \t]+)?([A-Za-z_]\w*)[ \t]*=[ \t]*"
    quoted = r"(\"(?:\\.|[^\"\\])*\"|'[^']*')[ \t]*;?(?:[ \t]+#.*|[ \t]*)$"
    bare = r"((?<==)#[^\n]*?|(?!#)[^\n]*?)[ \t]*(?:[ \t]#.*)?$"
    values: dict[str, str] = {}

    def unescape(match: re.Match[str]) -> str:
        escaped, name = match.groups()

        if name:
            return values.get(name, os.environ.get(name, ""))

        return {"n": "\n", "r": "\r", "t": "\t"}.get(escaped, escaped if escaped in '"\\$`' else match[0])

    lines = re.compile(f"{start}(?:{quoted}|{bare})", re.MULTILINE)

    for name, in_quotes, plain in lines.findall(pathlib.Path(path).read_text()):
        raw = in_quotes or plain

        if plain[:1] in ("'", '"'):
            raise SystemExit(
                f"{path}: {name} is quoted in a way this tool does not read. Use one pair of quotes, then nothing or a space and a comment."
            )

        special = {"'": r"(?!)()()", '"': r"\\(.)|\$\{(\w+)\}"}.get(raw[:1], r"(?!)()|\$\{(\w+)\}")
        values[name] = re.sub(special, unescape, in_quotes[1:-1] or plain)

    return values


def looks_like_production(path: str, values: dict[str, str]) -> bool:
    place = "/".join(pathlib.Path(path).resolve().parts[-2:]).lower()
    named = re.search(r"(?:^|[^a-z])(?:prod|production|live)(?:[^a-z]|$)", place)
    telling = re.compile(r"(?i:prod|production|live)|(?:.*[-_])?live[-_].*", re.DOTALL)

    return bool(named or any(map(telling.fullmatch, values.values())))
