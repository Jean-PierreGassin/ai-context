import json
import re
import sys
import urllib.parse

import env_file


def is_ordinary(name: str, value: str) -> bool:
    secret_name = re.compile(r"KEY|SECRET|TOKEN|PASS|PW|CRED|AUTH|DSN|SALT|PRIVATE|WEBHOOK|SIGN")
    plain = r"[A-Za-z]{0,8}|\d{0,10}|.{0,3}|(?:[a-z]+://)?(?:localhost|127\.0\.0\.1)(?::\d+)?/?"
    word = r"(?:[A-Z]?[a-z]{1,16}|[A-Z]{1,16}|v?\d{1,5})"
    words = rf"(?:[a-z]+://|[./])?{word}(?:[ ._:/-]{word})*/?"

    if re.search(r"://.*/.", value) and not re.fullmatch(plain, value):
        return False

    return bool(re.fullmatch(plain if secret_name.search(name.upper()) else f"{plain}|{words}", value))


def secrets_in(values: dict[str, str]) -> tuple[list[tuple[str, str]], list[str]]:
    hidden, visible = [], []

    for name, value in values.items():
        passwords = re.findall(r"://[^/\s:@]*:([^/\s]+)@", value)
        judged = [(name, value), *(("PASSWORD", password) for password in passwords)]
        hidden += [(name, piece) for sort, piece in judged if not is_ordinary(sort, piece)]

        if value and any(is_ordinary(sort, piece) for sort, piece in judged):
            visible.append(name)

    return hidden, visible


class Hider:
    def __init__(self, hidden: list[tuple[str, str]]) -> None:
        def forms(piece: str) -> set[str]:
            in_json = {json.dumps(piece, ensure_ascii=is_ascii)[1:-1] for is_ascii in (True, False)}
            in_addresses = {urllib.parse.quote(piece, safe=safe) for safe in ("", "/", "!'()*")}

            return {
                piece,
                urllib.parse.unquote(piece),
                *in_json,
                *(text.replace("/", "\\/") for text in in_json),
                *in_addresses,
            }

        written = {
            form.encode(): f"<{name} hidden>".encode()
            for name, piece in hidden
            for line in (piece, *(line for line in piece.splitlines() if not is_ordinary(name, line.strip())))
            for form in forms(line)
        }
        self.written = sorted(written.items(), key=lambda pair: -len(pair[0]))
        self.waiting = b""

    def hide(self, text: bytes) -> bytes:
        for form, name in self.written:
            text = text.replace(form, name)

        return text

    def feed(self, part: bytes) -> bytes:
        text = self.waiting + part
        cut = max(text.rfind(b"\n"), text.rfind(b"\r")) + 1 if self.written else len(text)
        self.waiting = text[cut:]

        return self.hide(text[:cut])

    def finish(self) -> bytes:
        return self.hide(self.waiting)


def load(path: str, is_allowed: bool) -> tuple[dict[str, str], Hider]:
    values = env_file.read(path)

    if env_file.looks_like_production(path, values) and not is_allowed:
        raise SystemExit(f"{path} looks like production. Ask the user. On a yes, add --production before the label.")

    hidden, visible = secrets_in(values)

    if visible:
        print(f"Not hidden, because the value or its password is plain: {', '.join(visible)}", file=sys.stderr)

    return values, Hider(hidden)
