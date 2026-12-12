import pathlib
import re
import tomllib


def read(path: pathlib.Path) -> dict[str, str]:
    head, *tables = re.split(r"^(?=[ \t]*\[)", path.read_text(), maxsplit=1, flags=re.MULTILINE)
    keys = dict(re.findall(r"^([\w-]+)[ \t]*=[ \t]*(.*)$", head, re.MULTILINE))

    return keys | dict(zip(["[tables]"], tables, strict=False))


def write(path: pathlib.Path, keys: dict[str, str]) -> str:
    text, old = (path.read_text(), read(path)) if path.exists() else ("", {})

    for key in [key for key in old if old[key] != keys.get(key)]:
        line = f"{key} = {keys[key]}\n" if key in keys else ""
        text = re.sub(rf"(?m)^{key}[ \t]*=.*\n?", line.replace("\\", r"\\"), text, count=1)

    text = "".join(f"{key} = {keys[key]}\n" for key in keys if key not in old) + text

    try:
        tomllib.loads(text)
    except ValueError as error:
        raise SystemExit(f"{path} cannot take these keys: {error}. Nothing was changed.") from error

    return text
