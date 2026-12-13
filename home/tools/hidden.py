import base64
import contextlib
import json
import re
import sys
import urllib.parse

import env_file

SECRET_NAME = re.compile(r"KEY|SECRET|TOKEN|PASS|PW|CRED|AUTH|DSN|SALT|PRIVATE|WEBHOOK|SIGN")


def is_ordinary(name: str, value: str) -> bool:
    plain = r"[A-Za-z]{0,8}|\d{0,10}|.{0,3}|(?:[a-z]+://)?(?:localhost|127\.0\.0\.1)(?::\d+)?/?"
    word = r"(?:[A-Z]?[a-z]{1,16}|[A-Z]{1,16}|v?\d{1,5})"
    words = rf"(?:[a-z]+://|[./])?{word}(?:[ ._:/-]{word})*/?"

    if re.search(r"://.*/.", value) and not re.fullmatch(plain, value):
        return False

    return bool(re.fullmatch(plain if SECRET_NAME.search(name.upper()) else f"{plain}|{words}", value))


def leaves(item: object) -> list[str]:
    if isinstance(item, str) and item.strip()[:1] in ("{", "["):
        with contextlib.suppress(ValueError):
            return leaves(json.loads(item))

    if isinstance(item, (dict, list)):
        return [leaf for inner in (item.values() if isinstance(item, dict) else item) for leaf in leaves(inner)]

    return [item if isinstance(item, str) else json.dumps(item)]


def parts(name: str, value: str) -> tuple[set[str], set[str]]:
    inner = leaves(value)
    guarded = set() if inner == [value] else {*inner}
    pieces = {value}

    for text in inner:
        sign_ins = re.findall(r"(?:://|^[^/\s:@]*(?=:))([^/\s?#]*)@", text)
        guarded |= {piece for sign_in in sign_ins for piece in (sign_in.rpartition(":")[2], sign_in.partition(":")[2])}
        guarded |= {*re.findall(r"=([^&;,\s]+)", text)}
        pieces |= {*text.replace("\\n", "\n").split("\n"), *re.split(r"[/:@?&=;,\s\"'`{}()<>|\[\]]+", text)}

    guarded |= {piece for piece in pieces if SECRET_NAME.search(name.upper()) and not re.fullmatch(".{0,3}", piece)}
    guarded |= {urllib.parse.unquote(piece) for piece in guarded}
    pieces |= {urllib.parse.unquote(piece) for piece in pieces}
    shown = {piece for piece in guarded if piece and is_ordinary("PASSWORD", piece)}

    unusual = {piece for piece in pieces if not is_ordinary(name, piece)}

    return (unusual | guarded) - shown - {""}, shown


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
    def __init__(self, values: dict[str, str]) -> None:
        found = [(name, piece) for name, value in values.items() for piece in sorted(parts(name, value)[0])]
        longest_first = sorted(found, key=lambda pair: -len(pair[1]))
        self.patterns = [(re.compile(written_as(piece)), f"<{name} hidden>".encode()) for name, piece in longest_first]
        self.waiting = b""

    def hide(self, text: bytes) -> bytes:
        def hide_decoded(match: re.Match[bytes]) -> bytes:
            group = 4
            run = urllib.parse.unquote_to_bytes(match[0].rstrip(b"=").replace(b"\\", b"")).translate(
                bytes.maketrans(b"-_", b"+/")
            )
            runs = [run[offset:] for offset in range(group)]
            decoded = [base64.b64decode(part[: len(part) - (len(part) % group == 1)] + b"==") for part in runs]
            found = (name for pattern, name in self.patterns if any(map(pattern.search, decoded)))

            return next(found, match[0])

        for pattern, name in self.patterns:
            text = pattern.sub(name, text)

        return re.sub(rb"(?:[A-Za-z0-9+/_-]|\\/|%2[BbFf]){6,}={0,2}", hide_decoded, text) if self.patterns else text

    def feed(self, part: bytes) -> bytes:
        text = self.waiting + part
        cut = max(text.rfind(b"\n"), text.rfind(b"\r")) + 1 if self.patterns else len(text)
        self.waiting = text[cut:]

        return self.hide(text[:cut])

    def finish(self) -> bytes:
        return self.hide(self.waiting)


def load(path: str, is_allowed: bool) -> tuple[dict[str, str], Hider]:
    values = env_file.read(path)

    if env_file.looks_like_production(path, values) and not is_allowed:
        raise SystemExit(f"{path} looks like production. Ask the user. On a yes, add --production before the label.")

    visible = [name for name, value in values.items() if value and is_ordinary(name, value)]
    partly = [
        f"{name} (a part of it)" for name, value in values.items() if name not in visible and parts(name, value)[1]
    ]

    if visible or partly:
        print(f"Visible in the output, because the value is plain: {', '.join(visible + partly)}", file=sys.stderr)

    return values, Hider(values)
