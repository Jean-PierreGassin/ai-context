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

    def unescape(match: re.Match[str]) -> str:
        escaped, name = match.groups()

        if name:
            return values.get(name, os.environ.get(name, ""))

        return {"n": "\n", "r": "\r", "t": "\t"}.get(escaped, escaped if escaped in '"\\$`' else match[0])

    for name, raw in re.findall(line, pathlib.Path(path).read_text(), re.MULTILINE):
        special = {"'": r"(?!)()()", '"': r"\\(.)|\$\{(\w+)\}"}.get(raw[:1], r"(?!)()|\$\{(\w+)\}")
        values[name] = re.sub(special, unescape, raw[1:-1] if raw[:1] in ("'", '"') else raw)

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


def parts(value: str) -> list[str]:
    sign_ins = re.findall(r"://([^/\s?#]*)@", value)
    found = [sign_in.partition(":")[2] or sign_in for sign_in in sign_ins]
    found += [word for name, word in re.findall(r"([\w.-]+)=([^&;,\s]+)", value) if is_secret(name, word)]

    if "://" in value and "@" in value and not sign_ins:
        found.append(value)

    return found


def secrets(values: dict[str, str]) -> list[tuple[str, str]]:
    found = []

    for name, value in values.items():
        words = [value, *parts(value)] if is_secret(name, value) else parts(value)
        found += [(name, form) for word in words if word for form in sorted({word, urllib.parse.unquote(word)})]

    return found


def written_as(value: str) -> bytes:
    characters = []

    for character in value:
        raw = character.encode()
        in_json = json.dumps(character)[1:-1].encode()
        percent = b"".join(b"%%%02x" % byte for byte in raw)
        forms = {raw, in_json, b"\\" + raw if character == "/" else raw, b"+" if character == " " else raw}
        in_hex = percent + b"|" + re.escape(b"\\u%04x" % ord(character))
        characters.append(b"(?:" + b"|".join(map(re.escape, sorted(forms))) + b"|(?i:" + in_hex + b"))")

    return b"".join(characters) + b"|(?i:" + value.encode().hex().encode() + b")"


class Hider:
    def __init__(self, found: list[tuple[str, str]]) -> None:
        lines = [
            (name, line)
            for name, value in found
            for line in {value, *value.replace("\\n", "\n").split("\n")}
            if not is_common(line)
        ]
        longest_first = sorted(lines, key=lambda pair: -len(pair[1]))
        self.patterns = [(re.compile(written_as(line)), f"<{name} hidden>".encode()) for name, line in longest_first]
        self.waiting = b""

    def hide(self, text: bytes) -> bytes:
        def hide_decoded(match: re.Match[bytes]) -> bytes:
            group = 4
            run = match[0].rstrip(b"=").replace(b"\\", b"").translate(bytes.maketrans(b"-_", b"+/"))
            runs = [run[offset:] for offset in range(group)]
            decoded = [base64.b64decode(part[: len(part) - (len(part) % group == 1)] + b"==") for part in runs]
            found = (name for pattern, name in self.patterns if any(map(pattern.search, decoded)))

            return next(found, match[0])

        for pattern, name in self.patterns:
            text = pattern.sub(name, text)

        return re.sub(rb"(?:[A-Za-z0-9+/_-]|\\/){6,}={0,2}", hide_decoded, text) if self.patterns else text

    def feed(self, part: bytes) -> bytes:
        text = self.waiting + part
        cut = max(text.rfind(b"\n"), text.rfind(b"\r")) + 1 if self.patterns else len(text)
        self.waiting = text[cut:]

        return self.hide(text[:cut])

    def finish(self) -> bytes:
        return self.hide(self.waiting)


def load(path: str, is_allowed: bool) -> tuple[dict[str, str], Hider]:
    values = read(path)

    if looks_like_production(path, values) and not is_allowed:
        raise SystemExit(f"{path} looks like production. Ask the user. On a yes, add --production before the label.")

    found = secrets(values)

    if plain := sorted({name for name, value in found if is_common(value)}):
        print(f"Too plain to hide in the output: {', '.join(plain)}", file=sys.stderr)

    return values, Hider([(name, value) for name, value in found if not is_common(value)])
