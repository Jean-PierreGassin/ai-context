import base64
import json
import os
import pathlib
import re
import sys
import urllib.parse

from leaks import SECRET


def read(path: str) -> dict[str, str]:
    quoted = r"\"(?:\\.|[^\"\\])*\"|'[^']*'"
    line = rf"^[ \t]*(?:export[ \t]+)?([A-Za-z_]\w*)[ \t]*=[ \t]*({quoted}|(?<==)#[^\n]*?|(?!#)[^\n]*?)[ \t]*(?:[ \t]#.*)?$"
    values: dict[str, str] = {}

    for name, raw in re.findall(line, pathlib.Path(path).read_text(), re.MULTILINE):
        value = raw[1:-1] if raw[:1] in ("'", '"') else raw

        if raw[:1] == '"':
            value = value.replace("\\n", "\n").replace('\\"', '"')

        if raw[:1] != "'":
            value = re.sub(r"\$\{(\w+)\}", lambda match: values.get(match[1], os.environ.get(match[1], "")), value)

        values[name] = value

    return values


def looks_like_production(path: str, values: dict[str, str]) -> bool:
    place = "/".join(pathlib.Path(path).resolve().parts[-2:]).lower()
    named = re.search(r"(?:^|[^a-z])(?:prod|production|live)(?:[^a-z]|$)", place)
    environment = [
        value for name, value in values.items() if name in ("APP_ENV", "NODE_ENV", "RAILS_ENV", "ENVIRONMENT")
    ]
    live_keys = [value for value in values.values() if re.search(r"(?:^|[-_])live[-_]", value)]

    return bool(named or live_keys or any(re.match("prod|live", value.lower()) for value in environment))


def is_common(value: str) -> bool:
    local_address = r"(?:https?://)?(?:localhost|127\.0\.0\.1)(?::\d+)?[a-z/]*"

    return bool(re.fullmatch(rf"[a-z]{{0,8}}|\d{{0,5}}|.{{0,3}}|{local_address}", value))


def is_secret(name: str, value: str) -> bool:
    telling_names = re.compile(r"KEY|SECRET|TOKEN|PASS|PWD|CRED|AUTH|DSN|SALT|PRIVATE|WEBHOOK|SIGN")
    random_text = re.compile(r"(?!/)(?=.*\d)(?=.*[A-Za-z])[\w+/=-]{16,}")

    return bool(telling_names.search(name.upper()) or SECRET.search(value) or random_text.fullmatch(value))


def secrets(values: dict[str, str]) -> list[tuple[str, str]]:
    passwords = {name: re.search(r"://[^/\s:@]*:([^@\s]+)@", value) for name, value in values.items()}
    found = [(name, value) for name, value in values.items() if value and is_secret(name, value)]

    return found + [(name, match[1]) for name, match in passwords.items() if match]


def spellings(found: list[tuple[str, str]]) -> dict[bytes, bytes]:
    hidden = {}

    for name, value in found:
        encoded = base64.b64encode(value.encode()).decode().rstrip("=")
        long_lines = [line for line in value.split("\n") if not is_common(line)]
        in_json = json.dumps(value)[1:-1]
        forms = [value, urllib.parse.quote(value, safe=""), in_json, in_json.replace("/", "\\/"), value.encode().hex()]

        for spelling in (*forms, encoded, encoded.translate(str.maketrans("+/", "-_")), *long_lines):
            hidden[spelling.encode()] = f"<{name} hidden>".encode()

    return dict(sorted(hidden.items(), key=lambda pair: -len(pair[0])))


def hide(text: bytes, hidden: dict[bytes, bytes]) -> tuple[bytes, bytes]:
    def hide_decoded(match: re.Match[bytes]) -> bytes:
        group = 4
        usable = match[1] if len(match[1]) % group != 1 else match[1][:-1]
        decoded = base64.b64decode(usable + b"=" * (-len(usable) % group))

        return next((name for spelling, name in hidden.items() if spelling in decoded), match[0])

    for spelling, name in hidden.items():
        text = text.replace(spelling, name)

    if hidden:
        text = re.sub(rb"([A-Za-z0-9+/]{8,})={0,2}", hide_decoded, text)

    longest = max(map(len, hidden), default=1) - 1
    starts = range(max(0, len(text) - longest), len(text))
    start = next((index for index in starts if any(word.startswith(text[index:]) for word in hidden)), len(text))
    unfinished = re.search(rb"[A-Za-z0-9+/=]{1,4096}\Z", text) if hidden else None
    start = min(start, unfinished.start()) if unfinished else start

    return text[:start], text[start:]


def load(path: str, is_allowed: bool) -> tuple[dict[str, str], dict[bytes, bytes]]:
    values = read(path)

    if looks_like_production(path, values) and not is_allowed:
        raise SystemExit(f"{path} looks like production. Ask the user. On a yes, add --production before the label.")

    found = secrets(values)

    if plain := sorted({name for name, value in found if is_common(value)}):
        print(f"Too plain to hide in the output: {', '.join(plain)}", file=sys.stderr)

    return values, spellings([(name, value) for name, value in found if not is_common(value)])
